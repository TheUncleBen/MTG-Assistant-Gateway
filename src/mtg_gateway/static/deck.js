(function () {
  "use strict";
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  var csrfInput = $("input[name=csrf]");
  var CSRF = csrfInput ? csrfInput.value : "";
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  var making = $("p.notice.making[data-made-poll]");
  if (making) {
    (function ask() {
      setTimeout(function () {
        fetch(making.getAttribute("data-made-poll"), { credentials: "same-origin", headers: { Accept: "application/json" } })
          .then(function (r) { return r.ok ? r.json() : null; })
          .then(function (d) { if (d && d.made) location.reload(); else ask(); })
          .catch(ask);
      }, 3000);
    })();
  }
  var busy = $("p.notice.saving[data-busy]");
  if (busy) {
    (function ask() {
      setTimeout(function () {
        fetch(busy.getAttribute("data-busy"), { credentials: "same-origin", headers: { Accept: "application/json" } })
          .then(function (r) { return r.ok ? r.json() : null; })
          .then(function (d) {
            if (d && d.busy === false) { location.reload(); return; }
            if (d && d.changes) window.MtgBox.setText(busy, "Saving " + (d.changes === 1 ? "1 change" : d.changes + " changes") + "…");
            ask();
          })
          .catch(ask);
      }, 2000);
    })();
  }
  var EDGE_SPEED = 1200, edgeAt = 0, edgeRest = 0;
  function edgeStep(y, box) {
    var zone = Math.min(96, window.innerHeight * 0.15), h = window.innerHeight;
    var d = y < zone ? -(zone - y) : y > h - zone ? y - (h - zone) : 0;
    if (d && box) {
      var r = box.getBoundingClientRect();
      if ((d < 0 && r.top >= zone) || (d > 0 && r.bottom <= h - zone)) d = 0;
    }
    var now = performance.now(), ms = edgeAt && now - edgeAt < 100 ? now - edgeAt : 1000 / 60;
    edgeAt = d ? now : 0;
    if (!d) { edgeRest = 0; return null; }
    var px = Math.max(-1, Math.min(1, d / zone)) * EDGE_SPEED * ms / 1000 + edgeRest;
    var step = px < 0 ? Math.ceil(px) : Math.floor(px);
    edgeRest = px - step;
    return step;
  }

  $$("#viewform, #listform").forEach(function (form) {
    if (form.hasAttribute("data-live")) return;
    $$("select", form).forEach(function (sel) {
      sel.addEventListener("change", function () { form.requestSubmit ? form.requestSubmit() : form.submit(); });
    });
  });

  var oddsBox = $("#odds");
  var oddsData = $("#odds-data");
  if (oddsBox && oddsData) {
    var odds;
    try { odds = JSON.parse(oddsData.textContent); } catch (e) { odds = null; }
    if (odds && odds.size) {
      var lf = [0];
      for (var i = 1; i <= odds.size; i++) lf.push(lf[i - 1] + Math.log(i));
      var lchoose = function (a, b) { return b < 0 || b > a ? -Infinity : lf[a] - lf[b] - lf[a - b]; };
      var pExact = function (N, K, n, k) {
        if (k > K || k > n || n - k > N - K) return 0;
        return Math.exp(lchoose(K, k) + lchoose(N - K, n - k) - lchoose(N, n));
      };
      var pAtLeast = function (N, K, n, k) {
        var p = 0;
        for (var j = k; j <= Math.min(K, n); j++) p += pExact(N, K, n, j);
        return p;
      };
      var oddsForm = $(".oddsform", oddsBox);
      var tbody = $("tbody", oddsBox);
      var renderOdds = function () {
        var mode = oddsForm.elements.mode.value;
        var k = Math.max(0, parseInt(oddsForm.elements.k.value, 10) || 0);
        var n = Math.min(odds.size, Math.max(1, parseInt(oddsForm.elements.n.value, 10) || 7));
        var group = odds.groups[oddsForm.elements.by.value] || {};
        tbody.textContent = "";
        Object.keys(group).forEach(function (name) {
          var K = group[name];
          var p = mode === "exact" ? pExact(odds.size, K, n, k) : pAtLeast(odds.size, K, n, k);
          var tr = el("tr");
          var nm = el("td", null, name);
          nm.title = name;
          tr.appendChild(nm);
          tr.appendChild(el("td", null, String(K)));
          tr.appendChild(el("td", null, (p >= 0.995 && p < 1 ? ">99" : Math.round(p * 100)) + "%"));
          tbody.appendChild(tr);
        });
      };
      oddsForm.addEventListener("submit", function (e) { e.preventDefault(); renderOdds(); });
      oddsForm.addEventListener("input", renderOdds);
      oddsForm.addEventListener("change", renderOdds);
      renderOdds();
    }
  }

  var q = $("#q");
  var cards = $("#cards");
  if (q && cards) {
    var items = null, stacks = null;
    var collect = function () {
      items = $$("[data-name]", cards);
      stacks = $$(".stack", cards).map(function (st) { return { el: st, cards: $$("[data-name]", st) }; });
    };
    if (window.MutationObserver) {
      new MutationObserver(function () { items = null; }).observe(cards, { childList: true, subtree: true });
    }
    var apply = function () {
      if (!items || !window.MutationObserver) collect();
      var needle = q.value.trim().toLowerCase();
      items.forEach(function (el) {
        el.style.display = !needle || el.getAttribute("data-name").indexOf(needle) >= 0 ? "" : "none";
      });
      stacks.forEach(function (st) {
        st.el.style.display = st.cards.some(function (el) { return el.style.display !== "none"; }) ? "" : "none";
      });
    };
    q.addEventListener("input", apply);
    if (q.form) q.form.addEventListener("submit", function (ev) { if (document.activeElement === q) { ev.preventDefault(); apply(); } });
  }


  if (cards && cards.classList.contains("deckview")) {
  var deckId = cards.getAttribute("data-deck");
  var own = cards.hasAttribute("data-own");
  var canDrag = cards.hasAttribute("data-drop");
  var serverFiltered = cards.hasAttribute("data-filtered");
  var grouping = cards.getAttribute("data-grouping");
  var byCategory = grouping === "category";
  var touch = window.matchMedia("(hover: none)").matches;
  var hoverRow = null;
  var placeHover = function () {
    var pic = hoverRow ? hoverRow.querySelector(".hover") : null;
    if (!pic) return;
    var r = hoverRow.getBoundingClientRect();
    var h = pic.offsetHeight || 312;
    pic.style.position = "fixed";
    pic.style.left = (r.left + 28) + "px";
    pic.style.top = Math.max(8, Math.min(r.top + 30, window.innerHeight - h - 8)) + "px";
  };
  cards.addEventListener("mouseover", function (e) {
    var row = e.target && e.target.closest ? e.target.closest("li.row") : null;
    hoverRow = row && cards.contains(row) ? row : null;
    placeHover();
  });
  cards.addEventListener("mouseleave", function () { hoverRow = null; });
  window.addEventListener("scroll", placeHover, { passive: true });
  var phone = function () {
    return window.matchMedia("(max-width: 599.98px)").matches ||
      window.matchMedia("(max-width: 1279.98px) and ((pointer: coarse) or (hover: none))").matches ||
      document.body.classList.contains("app");
  };
  var enc = encodeURIComponent;
  function readJson(attr, fallback) { try { return JSON.parse(cards.getAttribute(attr)) || fallback; } catch (e) { return fallback; } }
  var deckCats = readJson("data-cats", []);
  var sideCat = cards.getAttribute("data-side") || "Maybeboard";
  var excluded = readJson("data-excluded", []);
  function frontFace(name) { return (name || "").split(" // ")[0].trim().toLowerCase(); }
  function qtyOf(card) { return parseInt(card.getAttribute("data-qty"), 10) || 0; }
  function zoneOf(card) { return card.getAttribute("data-zone") === "side" ? "side" : "main"; }
  function catOf(card) { return card.getAttribute("data-cat") || ""; }
  function removeLabel(card) {
    if (zoneOf(card) !== "side") return "Remove from deck";
    return "Remove from \u201c" + (catsOf(card)[0] || sideCat) + "\u201d";
  }
  function catsOf(card) {
    var all = null;
    try { all = JSON.parse(card.getAttribute("data-allcats") || "null"); } catch (e) { all = null; }
    if (Array.isArray(all) && all.length) return all.filter(function (c) { return typeof c === "string" && c; });
    return catOf(card) ? [catOf(card)] : [];
  }
  function stackOf(card) { var st = card.closest(".stack"); return st ? st.getAttribute("data-group") : ""; }
  function money(n) { return "$" + Number(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  function stop(e) { e.preventDefault(); e.stopPropagation(); }

  var toastEl = null, toastTimer = null, toastMs = 0;
  function dismissToast() { if (toastEl) toastEl.remove(); toastEl = null; clearTimeout(toastTimer); }
  var unread = null, lastFaults = null, READ_MS = 6000;
  function halfUndone(p) { return !!p.rest && past.indexOf(p.rest) >= 0; }
  function unreadNow() { return unread && unread.el === toastEl ? unread : null; }
  ["pointerdown", "keydown"].forEach(function (kind) {
    document.addEventListener(kind, function (e) {
      if (!unread) return;
      var pressed = unread.el.contains(e.target);
      if (pressed && e.target.closest && e.target.closest("[data-once], [data-hist]")) return;
      if (!pressed && Date.now() - unread.at <= READ_MS) return;
      var left = unread.parts.filter(halfUndone);
      unread = left.length ? Object.assign(joinFaults(left, unread.at), { el: unread.el, tail: unread.tail, more: unread.more }) : null;
    }, true);
  });
  var goingWord = "", goingEl = null, goingTimer = null, goingOff = [];
  function going(word) {
    clearTimeout(goingTimer);
    goingWord = word;
    if (goingEl && toastEl && toastEl.contains(goingEl)) {
      if (goingEl.hasAttribute("data-alone")) dismissToast();
      else if (toastMs) { clearTimeout(toastTimer); toastTimer = setTimeout(dismissToast, toastMs); }
    }
    if (goingEl) goingEl.remove();
    goingEl = null;
    goingOff.forEach(function (b) { b.disabled = false; });
    goingOff = [];
    if (word) goingTimer = setTimeout(function () {
      var alone = !(toastEl && toastEl.isConnected);
      if (alone) toast("", { sticky: true });
      showGoing(alone);
    }, 1000);
  }
  function goOn() {
    if (!goingEl) return;
    toast("", { sticky: true });
    showGoing(true);
  }
  function showGoing(alone) {
    goingEl = el("span", "going", goingWord + (alone ? "" : " "));
    if (alone) goingEl.setAttribute("data-alone", "");
    clearTimeout(toastTimer);
    $(".msg", toastEl).insertBefore(goingEl, $(".msg", toastEl).firstChild);
    $$("[data-hist]", toastEl).forEach(function (b) { if (!b.disabled) { b.disabled = true; goingOff.push(b); } });
  }
  function toast(text, opts) {
    opts = opts || {};
    var waiting = opts.fault ? null : unreadNow();
    if (waiting) {
      waiting = joinFaults(waiting.parts, waiting.at);
      if (opts.error || opts.keep || (opts.sticky && opts.warn)) faultToast(text, opts);
      else showFaults(waiting, waiting.text + " " + text, opts.once || (opts.actions || []).filter(isHist));
      return null;
    }
    dismissToast();
    toastEl = el("div", "toast deck-toast" + (opts.error ? " error" : "") + (opts.warn ? " warn" : ""));
    toastEl.setAttribute("role", opts.error ? "alert" : opts.dialog ? "alertdialog" : "status");
    var msg = el("span", "msg", text);
    toastEl.appendChild(msg);
    var acts = el("span", "acts");
    (opts.actions || []).forEach(function (a) { acts.appendChild(a); });
    if (acts.firstChild) toastEl.appendChild(acts);
    var x = el("button", "close icon-only", "×");
    x.type = "button";
    x.setAttribute("aria-label", "Dismiss");
    x.addEventListener("click", function () {
      if (unreadNow()) unread = null;
      dismissToast();
      if (opts.onDismiss) opts.onDismiss();
    });
    toastEl.appendChild(x);
    document.body.appendChild(toastEl);
    toastMs = opts.error || opts.sticky ? 0 : opts.ms || 9000;
    if (toastMs) toastTimer = setTimeout(dismissToast, toastMs);
    if (goingEl && text) showGoing(false);
    return toastEl;
  }
  function putAway() {
    var waiting = unreadNow();
    if (!waiting) { dismissToast(); return; }
    var faults = joinFaults(waiting.parts, waiting.at);
    showFaults(faults, faults.text);
  }
  function faultToast(text, opts) {
    var before = unreadNow();
    var twice = before && opts.keep && before.text.indexOf(text) >= 0;
    var part = { text: twice ? "" : text, send: opts.retry || null, asked: opts.asked || 0, actions: opts.actions || [], error: !!opts.error, hist: !!opts.hist, entry: opts.entry || null, rest: opts.rest || null, changes: opts.changes || [], many: !!opts.many, what: opts.what || "", held: opts.held || "" };
    var woken = asleep.filter(function (p) { return !overtaken(p.changes, p.what, p.asked); });
    asleep = asleep.filter(function (p) { return woken.indexOf(p) < 0; }).slice(-50);
    var faults = joinFaults((before ? before.parts : []).concat(woken, part), Date.now());
    showFaults(faults, faults.text);
    return part;
  }
  function joinFaults(parts, at) {
    var actions = [], texts = [], retries = [];
    parts.forEach(function (p) {
      actions = actions.filter(function (a) {
        return a.hasAttribute("data-once") || !p.actions.some(function (b) { return b.textContent === a.textContent && b.href === a.href; });
      }).concat(p.actions);
      var late = !!p.send && (overtaken(p.changes, p.what, p.asked) || (p.what === "Removal" && parts.some(function (o) {
        return o.send && o.asked > p.asked && o.changes.some(function (a) { return p.changes.some(function (b) { return sameCard(a, b); }); });
      })));
      var text = late ? withHeld(p.text, p.held) : p.text;
      if (p.send && !late) retries.push(p.send);
      if (text && texts.indexOf(text) < 0) texts.push(text);
    });
    return {
      parts: parts, actions: actions, at: at, text: texts.join(" "), retries: retries,
      error: parts.some(function (p) { return p.error; })
    };
  }
  function sameCard(a, b) {
    if (a.card && a.card === b.card) return true;
    if (a.custom_card_id || b.custom_card_id) return a.custom_card_id === b.custom_card_id;
    if (!a.card_name || frontFace(a.card_name) !== frontFace(b.card_name)) return false;
    if (a.action === "add" || b.action === "add") return true;
    if (a.relation_id && b.relation_id) return String(a.relation_id) === String(b.relation_id);
    return (a.zone || "main") === (b.zone || "main");
  }
  var touches = [], tick = 0, asleep = [];
  var KINDS = { add: "Add", remove: "Removal", set_category: "Move", set_quantity: "Quantity", set_finish: "Finish", set_printing: "Printing", set_mana_value: "Mana value",
    set_companion: "Companion", set_back_face: "Show back face" };
  function noteTouch(changes, what, whole) {
    tick++;
    changes.forEach(function (ch) { touches.push({ change: ch, what: what || KINDS[ch.action] || ch.action, at: tick }); });
    touches.splice(0, Math.max(0, touches.length - 1000));
    var waiting = faultsNow(), hit = false, left = [];
    if (!waiting) return;
    waiting.parts.forEach(function (p) {
      var mine = p.changes.some(function (old) { return changes.some(function (ch) { return sameCard(old, ch) && passes(p.what, what || KINDS[ch.action] || ch.action); }); });
      if (!mine || (p.many && !p.send)) { left.push(p); return; }
      hit = true;
      var same = changes.some(function (ch) { return (what || KINDS[ch.action]) === p.what; });
      if (p.send && !p.many && (whole || (p.what !== "Removal" && !same))) asleep.push(p);
      if (p.many) left.push(Object.assign({}, p, { text: withHeld(p.text, p.held), send: null, was: whole ? p : null, by: tick }));
    });
    if (!hit) return;
    if (!left.length) { dismissToast(); return; }
    var faults = joinFaults(left, waiting.at);
    showFaults(faults, faults.text + waiting.tail, waiting.more);
  }
  function wake(at) {
    touches = touches.filter(function (t) { return t.at !== at; });
    var before = unreadNow(), again = function (p) { return !!p.was && p.by === at; };
    var woken = asleep.filter(function (p) { return !overtaken(p.changes, p.what, p.asked); });
    if (!woken.length && !(before && before.parts.some(again))) return;
    asleep = asleep.filter(function (p) { return woken.indexOf(p) < 0; });
    var parts = (before ? before.parts : []).map(function (p) { return again(p) ? p.was : p; });
    var faults = joinFaults(parts.concat(woken), Date.now());
    showFaults(faults, faults.text);
  }
  function withHeld(text, held) { return text + (held && text.indexOf("Paste a list") < 0 ? held : ""); }
  function overtaken(changes, what, asked) {
    return touches.some(function (t) {
      if (t.at <= asked || !changes.some(function (ch) { return sameCard(ch, t.change); })) return false;
      return (what !== "Add" || t.what !== "Add") && passes(what, t.what);
    });
  }
  function forget(changes, what, marks) {
    touches = touches.filter(function (t) {
      return t.what !== what || marks.indexOf(t.at) < 0 || !changes.some(function (ch) { return sameCard(ch, t.change); });
    });
  }
  function passes(what, later) {
    return !what || what === "Custom" || what === "Removal" || later === "Removal" || later === "Move" || later === "Add" || what === later ||
      (what === "Finish" && later === "Printing") || (what === "Printing" && later === "Finish");
  }
  function faultsNow() { return toastEl && lastFaults && lastFaults.el === toastEl ? lastFaults : null; }
  function cardOf(card) {
    if (isCustom(card)) return { custom_card_id: customIdOf(card) };
    return { card: card, card_name: card.getAttribute("data-card"), zone: zoneOf(card), relation_id: card.getAttribute("data-rel") };
  }
  function correctFault(part, text) {
    if (!faultsNow() || lastFaults.parts.indexOf(part) < 0) return;
    var faults = joinFaults(lastFaults.parts.map(function (p) {
      return p === part ? Object.assign({}, p, { text: text, send: null, error: false }) : p;
    }), lastFaults.at);
    showFaults(faults, faults.text + lastFaults.tail, lastFaults.more);
  }
  function isHist(a) { return a.hasAttribute("data-hist"); }
  function showFaults(faults, said, more) {
    var shown = faults.actions.concat(more || []).filter(function (a, i, all) {
      if (!isHist(a)) return true;
      if (!(a.textContent === "Redo" ? future : past).length) return false;
      a.disabled = false;
      return !all.slice(i + 1).some(function (b) { return isHist(b) && b.textContent === a.textContent; });
    }), retries = faults.retries;
    if (retries.length) {
      var again = el("button", "btn", "Try again");
      again.type = "button";
      again.addEventListener("click", function () {
        var left = faults.parts.filter(function (p) { return !p.send && halfUndone(p); });
        dismissToast();
        if (left.length) { left = joinFaults(left, faults.at); showFaults(left, left.text); }
        else goOn();
        retries.forEach(function (send) { send(); });
      });
      shown.push(again);
    }
    faults.more = more;
    faults.tail = said.slice(faults.text.length);
    faults.el = toast(said, { error: faults.error, warn: !faults.error, sticky: true, actions: shown, fault: true });
    unread = lastFaults = faults;
  }

  var Fetch = window.MtgFetch;
  function api(path, body, saveId, signal) {
    return Fetch.json(path, {
      method: "POST", body: JSON.stringify(body), csrf: CSRF, headers: saveId ? { "X-Save-Id": saveId } : null, signal: signal, reads: body.refresh === true
    });
  }
  function post(path, body, saveId) {
    var stopper = new AbortController();
    var limit = new Promise(function (resolve, reject) {
      setTimeout(function () {
        var out = new Error("The gateway didn't answer in time.");
        out.lost = out.noConnection = true;
        reject(out);
        stopper.abort();
      }, POST_MS);
    });
    return Promise.race([api(path, body, saveId, stopper.signal), limit]).then(function (d) {
      var twice = !!d && d.error === "already_applied";
      if (d && (d.lost || twice || (!d.ok && d.status >= 500 && !d.rows))) {
        var out = new Error(d.message);
        out.code = d.error || "";
        out.server = out.lost = true;
        out.noConnection = twice;
        out.told = !d.lost && !twice;
        out.said = d.error === "server_error" ? "The gateway hit an unexpected problem; it was logged" : "";
        throw out;
      }
      return d;
    }, function (err) {
      if (!err || !err.noConnection || err.lost) throw err;
      return Fetch.json("/api/v1/saves/" + saveId, { cache: "no-store" }).then(function () { err.lost = true; throw err; }, function () { err.unsent = true; throw err; });
    });
  }
  var SAVING_TRIES = 80, POST_MS = 90000;
  var SOME_SAVED = "Archidekt may have saved only a part of it; this is what the deck shows now.";
  var SHOWN_NOW = "The gateway's answer got lost; this is what the deck shows now.";
  function readRows(names) {
    var part = names.slice(0, 40), rest = names.slice(40);
    return Fetch.tries(function () {
      return api(editUrl, { refresh: true, names: part, view: viewNow(), group: grouping || "category", sort: sortNow() }).then(function (d) {
        if (!d.ok || !d.rows) { var out = new Error(d.message || "The deck could not be read."); out.code = d.error || ""; throw out; }
        return d;
      });
    }).then(function (d) {
      if (!rest.length) return d;
      return readRows(rest).then(function (more) { more.rows = d.rows.concat(more.rows); return more; });
    });
  }
  function viewNow() { var vf = $("#viewform"); return vf && vf.elements.view ? vf.elements.view.value : ""; }
  function sortNow() { var vf = $("#viewform"); return vf && vf.elements.sort ? vf.elements.sort.value : "name"; }
  function settle(saveId, sentAt, err, read) {
    return Fetch.saveState(saveId, sentAt).then(function (found) {
      var state = found.state;
      if (state === "absent") {
        var left = err.told ? Object.assign(err, { lost: false, settled: true }) : lostError(err, "absent", null);
        left.notSent = !!found.unwritten;
        throw left;
      }
      return read().catch(function () { return null; }).then(function (d) {
        if (state !== "saved") throw lostError(err, d ? state : "", d);
        return Object.assign({}, d, found.warnings ? { warnings: found.warnings } : {}, ["removed", "grown", "new_rows", "already", "back_rows"].reduce(function (o, k) { if (found[k]) o[k] = found[k]; return o; }, {}));
      });
    }, function (why) {
      var out = lostError(err, "", null);
      out.signedOut = !!(why && why.signedOut);
      throw out;
    });
  }
  function lostError(err, state, answer) {
    var out = new Error((err.said || (err.noConnection ? "The connection was lost" : "The gateway's answer could not be read")) + "; nothing was changed.");
    out.lost = out.settled = true;
    if (state === "absent") return out;
    out.unsure = true;
    out.answer = answer;
    out.unknown = !answer;
    out.message = answer ? SHOWN_NOW : unknownText();
    return out;
  }
  function unknownText(what, changes, name) {
    if (what === "Add" && changes.length === 1)
      return "It is not known whether " + addedName(changes[0]) + (changes[0].quantity > 1 ? " were" : " was") + " added. Reload the page to see.";
    var named = what === "Add" ? "the added cards were" :
      what === "Removal" ? "the removal was" : what === "Move" ? "the move was" : name ? "the change to " + name + " was" : "the change was";
    return "It is not known whether " + named + " saved. Reload the page to see.";
  }
  function unknownActions(err) { return [err.signedOut ? signInAction() : reloadAction()]; }
  function reloadAction() {
    var b = el("button", "btn", "Reload");
    b.type = "button";
    b.addEventListener("click", function () { location.reload(); });
    return b;
  }
  function signInAction() { return Fetch.signInLink("btn"); }
  var editUrl = "/api/v1/decks/" + enc(deckId) + "/edit";
  var saving = false, awaiting = 0, saves = 0;
  (window.mtgHolds = window.mtgHolds || []).push(function () {
    return customBusy() || saving || awaiting > 0 || histBusy || bgCount > 0 || qtySteps.some(function (s) { return s.timer || s.queued; });
  });
  var leavingNow = false;
  function customBusy() { return customOpen > 0 || customSteps.length > 0; }
  function holding() { return own && !leavingNow && (customBusy() || saving || awaiting > 0 || histBusy || bgCount > 0 || qtySteps.length > 0); }
  function askToLeave(ev, go) {
    ev.preventDefault();
    ask({
      title: "Leave before the changes are saved?",
      text: "Changes to this deck are still being saved. Those that wait their turn are lost when you leave now.",
      ok: "Leave anyway", danger: true, cancel: "Stay", focus: "cancel",
      onOk: function () { leavingNow = true; go(); }
    });
  }
  window.addEventListener("beforeunload", function (ev) { if (holding()) { ev.preventDefault(); ev.returnValue = ""; } });
  window.addEventListener("pageshow", function () { leavingNow = false; });
  document.addEventListener("click", function (ev) {
    if (ev.defaultPrevented || ev.button || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey || !holding()) return;
    var a = ev.target.closest && ev.target.closest("a[href]");
    if (!a || (a.target && a.target !== "_self") || a.hasAttribute("download") || !/^https?:$/.test(a.protocol)) return;
    if (a.hash && a.href.split("#")[0] === location.href.split("#")[0]) return;
    askToLeave(ev, function () { location.href = a.href; });
  });
  document.addEventListener("submit", function (ev) {
    if (ev.defaultPrevented || !holding() || ev.target.target && ev.target.target !== "_self") return;
    var form = ev.target;
    askToLeave(ev, function () { form.submit(); });
  });
  var asking = null;
  function rejectProposal(pid, leaving) {
    var o = { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-CSRF-Token": CSRF }, body: "{}" };
    if (leaving) {
      o.keepalive = true;
      if (window.MtgMenu && window.MtgMenu.oweReject) window.MtgMenu.oweReject(pid);
    }
    try { fetch("/api/v1/proposals/" + enc(pid) + "/reject", o).catch(function () {  }); } catch (e) {  }
  }
  window.addEventListener("pagehide", function () { if (asking) { rejectProposal(asking, true); asking = null; } });
  function ask(question) {
    closeMenu();
    window.MtgBox.confirm(question);
  }
  function askConfirm(why, pid, about) {
    asking = pid;
    var declined = false;
    var decline = function () {
      if (declined) return;
      declined = true;
      asking = null;
      rejectProposal(pid);
    };
    var removal = /^This removes (\d+) (different )?cards/.exec(why || "");
    if (removal && window.MtgBox) {
      return new Promise(function (resolve) {
        var n = removal[1], what = n + (removal[2] ? " different cards" : n === "1" ? " card" : " cards");
        var copies = n + (n === "1" ? " copy" : " copies");
        var body = el("div");
        body.appendChild(el("p", "", about && about.cat ? "They come out of “" + about.cat + "”." : "They come out of the deck."));
        if (about && about.custom) body.appendChild(el("p", "muted small", "Restoring a snapshot doesn't put custom cards back."));
        var answered = false;
        ask({
          title: about && about.name ? "Remove " + copies + " of “" + about.name + "”?" : "Remove " + what + "?",
          body: body, ok: "Remove " + what, danger: true, cancel: "Keep them",
          onOk: function () { answered = true; asking = null; resolve(true); },
          onClose: function () { if (!answered) { decline(); resolve(false); } }
        });
      });
    }
    return new Promise(function (resolve) {
      var answered = false;
      ask({
        title: "Save anyway?", text: why, ok: "Save anyway", danger: true, cancel: "Don't save", focus: "cancel",
        onOk: function () { answered = true; asking = null; resolve(true); },
        onClose: function () { if (!answered) { decline(); resolve(false); } }
      });
    });
  }
  function reprinted(card, r, rows) {
    var name = card.getAttribute("data-card");
    return savedOf(card).set.toUpperCase() !== (String(r.set_code || "") + " " + (r.collector_number || "")).trim().toUpperCase() &&
      sameFace(rows, name).length === 1 && savedRows(name, "main").concat(savedRows(name, "side")).length === 1;
  }
  function sameAs(card, r, rows) {
    var is = savedOf(card), was = splitLabel(is.label), has = splitLabel(r.label), other = reprinted(card, r, rows);
    var value = r.mana_value === null || r.mana_value === undefined ? "" : String(Number(r.mana_value));
    return (other ? is.finish === finishWord(r.finish || "Normal") : looksLike(card, r)) && r.qty === is.qty && r.zone === is.zone && JSON.stringify(r.categories || []) === JSON.stringify(is.cats) &&
      was.name === has.name && tagColour(was) === tagColour(has) && value === String(is.value || "") &&
      !!r.companion === is.companion && !!r.back_face === is.back_face && ((r.notes || "") === (card.getAttribute("data-notes") || "") || other && !r.notes);
  }
  function renamed(changes, rows) {
    var to = Object.create(null), now = [];
    var sure = changes.every(function (ch) {
      if (rowOf(ch, rows)) return true;
      var there = sameFace(rows, ch.card_name), known = savedRows(ch.card_name, "main").concat(savedRows(ch.card_name, "side"));
      var found = there.filter(function (r) { return !known.some(function (c) { return rowRel(c) === r.relation_id; }); });
      known = known.filter(function (c) { return !there.some(function (r) { return rowRel(c) === r.relation_id; }); });
      if (known.length !== 1 || found.length !== 1 || rowRel(known[0]) !== ch.relation_id || !sameAs(known[0], found[0], rows)) return false;
      to[ch.relation_id] = found[0].relation_id;
      now.push([known[0], found[0].relation_id]);
      return true;
    });
    if (!sure) return null;
    Object.keys(to).forEach(function (old) { newRel[old] = String(to[old]); });
    now.forEach(function (n) { n[0].setAttribute("data-rel", String(n[1])); });
    return function (list) {
      return list.map(function (ch) { return to[ch.relation_id] ? Object.assign({}, ch, { relation_id: to[ch.relation_id] }) : ch; });
    };
  }
  function newOnes(there, known, added) {
    var out = there.filter(function (r) { return known.indexOf(String(r.relation_id)) < 0; });
    if (!added) return out.length === 1 ? out : [];
    return out.filter(function (r) { return added.indexOf(r.relation_id) >= 0; });
  }
  function nameAdded(inverse, changes, rows, stale, added) {
    var sure = true;
    var out = (inverse || []).map(function (inv) {
      if (inv.action !== "remove" || inv.relation_id) return inv;
      var there = sameFace(rows, inv.card_name).filter(function (r) { return r.zone === (inv.zone || "main"); });
      var n = changes.reduce(function (t, ch) { return t + (sameRow(inv, ch) ? ch.quantity || 1 : 0); }, 0);
      if (!there.length) { sure = sure && !!stale; return Object.assign({}, inv, { made: n }); }
      var known = savedRows(inv.card_name, inv.zone || "main").map(function (c) { return c.getAttribute("data-rel"); });
      var ours = newOnes(there, known, added).filter(function (r) { return r.qty === n; });
      if (ours.length !== 1) { sure = false; return inv; }
      return Object.assign({}, inv, { relation_id: ours[0].relation_id, made: n });
    });
    return sure ? out : null;
  }
  function rowsBefore(name, d) {
    var rows = Object.create(null), fresh = !d.stale && d.rows, hidden = fresh ? 0 : hiddenOf(name);
    if (fresh) sameFace(d.rows, name).forEach(function (r) { rows[r.relation_id] = r.qty; });
    else ["main", "side"].forEach(function (zone) {
      savedRows(name, zone).forEach(function (c) { if (rowRel(c)) rows[rowRel(c)] = savedOf(c).qty; });
    });
    d.new_rows.forEach(function (rel) { delete rows[rel]; });
    d.grown.forEach(function (r) {
      if (frontFace(r.name) !== frontFace(name)) return;
      if (rows[r.relation_id] === undefined) hidden = Math.max(0, hidden - r.was);
      rows[r.relation_id] = r.was;
    });
    return { rows: rows, hidden: hidden };
  }
  function finishAdded(ch) { return finishWord(ch.finish || (ch.foil === true ? "foil" : "Normal")); }
  function printKey(o) { return ((o.set_code || "") + " " + (o.collector_number || "")).trim().toLowerCase(); }
  function toFind(changes, d) {
    var want = Object.create(null), added = Object.create(null), out = [];
    changes.forEach(function (ch) {
      var key = countKey(ch), face = frontFace(ch.card_name), n = ch.quantity || 1;
      if (!want[key]) want[key] = { name: ch.card_name, zone: ch.zone === "side" ? "side" : "main", n: 0 };
      if (!added[face]) added[face] = { lines: [], least: n, grown: [] };
      want[key].n += n;
      added[face].lines.push({ n: n, finish: finishAdded(ch), set: printKey(ch), plain: !ch.finish && ch.foil === undefined });
      added[face].least = Math.min(added[face].least, n);
    });
    d.grown.forEach(function (r) {
      var w = want[countKey({ zone: r.zone, card_name: r.name })], of = added[frontFace(r.name)], grew = r.qty - r.was;
      if (!w) return;
      w.n -= grew;
      of.grown.push({ rel: r.relation_id, n: grew });
      out.push(Object.assign({ action: "set_quantity", card_name: r.name, relation_id: r.relation_id, quantity: r.was, to: r.qty, grew: grew, among: d.new_rows, before: rowsBefore(r.name, d) }, r.zone === "side" ? { zone: "side" } : {}));
    });
    var keys = Object.keys(want).filter(function (key) { return want[key].n; });
    if (keys.some(function (key) { return want[key].n < 0; })) return null;
    return out.concat(keys.map(function (key) {
      var w = want[key];
      return Object.assign({ action: "remove", card_name: w.name, made: w.n, added: added[frontFace(w.name)], among: d.new_rows, before: rowsBefore(w.name, d) }, w.zone === "side" ? { zone: "side" } : {});
    }));
  }
  function asAdded(inverse, changes, d) {
    if (!d.grown || !d.new_rows || changes.some(function (ch) { return ch.action !== "add"; }))
      return nameAdded(inverse, changes, d.rows || [], d.stale, d.new_rows);
    if (d.stale || !d.rows) return toFind(changes, d);
    var want = Object.create(null), out = [];
    changes.forEach(function (ch) { want[countKey(ch)] = (want[countKey(ch)] || 0) + (ch.quantity || 1); });
    var takes = function (r, n, inv) {
      var key = countKey({ zone: r.zone, card_name: r.name });
      if (want[key] === undefined) return;
      want[key] -= n;
      if (r.zone === "side") inv.zone = "side";
      out.push(Object.assign(inv, { card_name: r.name, relation_id: r.relation_id, before: rowsBefore(r.name, d) }));
    };
    d.grown.forEach(function (r) { takes(r, r.qty - r.was, { action: "set_quantity", quantity: r.was, to: r.qty, grew: r.qty - r.was }); });
    (d.rows || []).forEach(function (r) { if (d.new_rows.indexOf(r.relation_id) >= 0) takes(r, r.qty, { action: "remove", made: r.qty, look: { finish: finishWord(r.finish || "Normal"), set: ((r.set_code || "") + " " + (r.collector_number || "")).toLowerCase() } }); });
    return Object.keys(want).every(function (key) { return want[key] === 0; }) ? out : null;
  }
  function isSo(err, changes) {
    return err.code === "invalid" && !err.answered && /exactly as it is|already has \d+ in this deck/.test(err.message) &&
      changes.every(function (ch) { return ch.seen !== undefined || !!ch.rows_left; });
  }
  function copiesIn(rows, ch) { return sameFace(rows, ch.card_name).reduce(function (t, r) { return t + (r.zone === (ch.zone || "main") ? r.qty : 0); }, 0); }
  function shows(name, n) { return "The deck shows " + copies(n) + " of " + name; }
  function thereToast(changes, rows) {
    var names = namesOf(changes), one = names.length === 1 ? changes[0] : null, adds = addsOf(changes).length > 0;
    var row = one && rows && rowOf(one, rows);
    var n = one && rows ? copiesIn(rows, one) : 0;
    var text = one && one.action === "remove" ? "Saved." :
      !adds ? (row ? shows(one.card_name, row.qty) : "The deck shows this") + " already; nothing was sent." :
      (n ? shows(one.card_name, n) : "The deck shows these copies") + " now. Yours may be among them, so nothing was sent again. Add " + (one ? "it" : "them") + " again if any are missing.";
    toast(text, { warn: adds, sticky: adds, actions: rows ? [historyLink()] : [reloadAction()] });
  }
  function savedUnread(changes, undoChanges, opts, d) {
    d.applied = true;
    tally(changes);
    var ended = d.ended = opts.replay ? "" : record(changes, asTaken(asAdded(undoChanges, changes, d), d), opts.group);
    toast((opts.note || "Saved. Snapshot kept under History.") + ended + " The deck could not be read again; reload the page to see it.", { warn: true, sticky: true, actions: (!opts.replay && past.length ? [histButton("Undo", undoLast)] : []).concat(reloadAction()) });
    return d;
  }
  function shownCopies(name, zone) { return savedRows(name, zone).reduce(function (n, c) { return n + savedOf(c).qty; }, 0); }
  var hiddenCopies = Object.create(null);
  function countHidden() {
    var all = readJson("data-counts", {});
    hiddenCopies = Object.create(null);
    Object.keys(all).forEach(function (key) {
      var zone = key.slice(0, 4), face = key.slice(5);
      hiddenCopies[countKey({ zone: zone, card_name: face })] = Math.max(0, all[key] - shownCopies(face, zone));
    });
  }
  function hiddenOf(name) {
    return ["main", "side"].reduce(function (n, zone) { return n + (hiddenCopies[countKey({ zone: zone, card_name: name })] || 0); }, 0);
  }
  function inFilter(r) {
    var needle = serverFiltered ? (new URLSearchParams(location.search).get("q") || "").trim().toLowerCase() : "";
    if (!needle) return true;
    var at = / data-type='([^']*)'/.exec(r.html || "");
    var type = at ? at[1].replace(/&#x27;|&#39;/g, "'").replace(/\b(Basic|Legendary|Snow|World)\b/g, "").replace(/\s*\u2014\s*|\s+/g, " ").trim() : "";
    return [r.name, type, r.set_code].join(" ").toLowerCase().indexOf(needle) >= 0;
  }
  function hiddenAfter(rows, names) {
    if (cards.hasAttribute("data-counts")) names.forEach(function (name) {
      ["main", "side"].forEach(function (zone) {
        var n = sameFace(rows, name).reduce(function (t, r) { return t + (r.zone === zone ? r.qty : 0); }, 0);
        hiddenCopies[countKey({ zone: zone, card_name: name })] = Math.max(0, n - shownCopies(name, zone));
      });
    });
  }
  function seenNow(ch) { return shownCopies(ch.card_name, ch.zone || "main") + (hiddenCopies[countKey(ch)] || 0); }
  var counted = Object.create(null);
  function countKey(ch) { return (ch.zone === "side" ? "side" : "main") + "\u0000" + frontFace(ch.card_name); }
  function tally(changes) {
    changes.forEach(function (ch) {
      if (["add", "set_quantity", "remove"].indexOf(ch.action) < 0 || (ch.action !== "add" && ch.seen === undefined)) return;
      var by = ch.action === "add" ? ch.quantity || 1 : (ch.action === "remove" ? 0 : ch.quantity) - ch.seen;
      counted[countKey(ch)] = (counted[countKey(ch)] || 0) + by;
    });
  }
  function countBase(ch) { return seenNow(ch) - (counted[countKey(ch)] || 0); }
  var notesTold = Object.create(null);
  function saveEdit(changes, undoChanges, opts) {
    opts = opts || {};
    if (saving) return Promise.reject(new Error("Another change is still saving; one moment."));
    changes.forEach(function (ch) { if (ch.action === "remove" && ch.relation_id && !ch.seen) ch.seen = countOf(ch) || undefined; });
    saving = true;
    saves++;
    if (!opts.asked) noteTouch(changes, "", true);
    var at = opts.asked ? 0 : tick;
    var saveId = Fetch.saveId(), sentAt = Date.now();
    var body = opts.proposalId ? { proposal_id: opts.proposalId, version: opts.version, changes: changes } : { changes: changes, confirmed: opts.confirmed === true };
    var told = opts.told || Object.keys(notesTold).filter(function (n) { return changes.some(function (ch) { return ch.card_name === n; }); });
    if (told.length) body.notes_told = told;
    told.forEach(function (n) { delete notesTold[n]; });
    body.view = viewNow();
    body.group = grouping || "category";
    body.sort = sortNow();
    if (opts.backup) body.archidekt_backup = true;
    sending(saveId, sentAt, namesOf(changes));
    return post(editUrl, body, saveId).then(function (d) {
      if (d.ok && d.applied) {
        saving = false;
        applyAnswer(d, changes, undoChanges, opts.replay, opts.note, opts.warnings, opts.group);
        return d;
      }
      if (d.ok && d.needs_confirm) {
        saving = false;
        var agreed = (opts.agreed || grouped && grouped.agreed) && /^This removes /.test(d.why || "");
        var word = goingWord;
        if (!agreed) going("");
        return (agreed ? Promise.resolve(true) : askConfirm(d.why, d.proposal_id)).then(function (yes) {
          if (!yes) { var c = new Error("Nothing was changed."); c.cancelled = true; throw c; }
          if (word && !agreed) going(word);
          return saveEdit(changes, undoChanges, { proposalId: d.proposal_id, version: d.version, replay: opts.replay, note: opts.note, warnings: opts.warnings, backup: opts.backup, asked: opts.asked, told: told, group: opts.group });
        });
      }
      saving = false;
      if (d.ok && d.status === 202 && d.proposal_id) {
        awaiting++;
        var done = function () { awaiting--; };
        return awaitApply(d.proposal_id, changes, undoChanges, opts).then(function (x) { done(); return x; }, function (e) { done(); throw e; });
      }
      if (d.ok && d.proposal_id) { leavingNow = true; location.href = "/proposals/" + enc(d.proposal_id); return d; }
      var failed = new Error(d.message || "The change could not be saved.");
      failed.code = d.error || "";
      failed.answered = !!opts.proposalId;
      if (d.may_have_changed && d.rows) failed.answer = d;
      failed.notSent = !failed.answer;
      if (["not_found", "invalid"].indexOf(failed.code) < 0 || !changes || changes.some(function (ch) { return ch.action === "add" && ch.seen === undefined && !ch.rows_left; })) throw failed;
      var wrote = !!failed.answer, there = isSo(failed, changes);
      saving = true;
      return readRows(namesOf(changes)).catch(function () { return null; }).then(function (r) {
        saving = false;
        there = there || !!r && !wrote && changes.every(function (ch) { return ch.action === "remove" && !sameFace(r.rows, ch.card_name).length; });
        if (there) {
          r = r || {};
          r.applied = r.there = true;
          r.back_rows = d.back_rows;
          if (r.rows) applyAnswer(r, changes, undoChanges, true);
          if (!opts.replay) thereToast(changes, r.rows);
          return r;
        }
        failed.gone = !!r && /was changed somewhere else;/.test(failed.message) || !!r && changes.some(function (ch) { return ch.action !== "add" && !rowOf(ch, r.rows); });
        saving = true;
        return (r && !wrote && !opts.recounted && !opts.proposalId ? recounted(changes, undoChanges, r.rows) : Promise.resolve(null)).then(function (fresh) {
          saving = false;
          if (fresh) return saveEdit(fresh.changes, fresh.inverse, Object.assign({}, opts, { recounted: true, told: told }));
          var now = failed.gone && !wrote && !opts.renamed && !opts.proposalId ? renamed(changes, r.rows) : null;
          if (now) return saveEdit(now(changes), undoChanges && now(undoChanges), Object.assign({}, opts, { renamed: true, told: told }));
          if (r && changes.some(function (ch) {
            var row = rowOf(ch, r.rows);
            if (ch.seen === undefined) return false;
            return ch.action === "add" ? copiesIn(r.rows, ch) !== ch.seen : row && row.qty !== ch.seen;
          })) failed.gone = true;
          if (failed.gone) failed.answer = r;
          throw failed;
        });
      });
    }).catch(function (err) {
      saving = false;
      if (err instanceof Error) err.changes = changes;
      if (!err || !err.lost || err.settled) throw err instanceof Error ? err : new Error("The change could not be saved.");
      saving = true;
      return settle(saveId, sentAt, err, function () { return readRows(namesOf(changes)); }).then(function (d) {
        saving = false;
        d.applied = true;
        if (!d.rows) return savedUnread(changes, undoChanges, opts, d);
        applyAnswer(d, changes, undoChanges, opts.replay, opts.note, opts.warnings, opts.group);
        return d;
      }, function (left) {
        left.changes = changes;
        if (opts.proposalId && !left.unsure) rejectProposal(opts.proposalId);
        saving = false;
        throw left;
      });
    }).then(function (d) { sent(saveId); return d; }, function (err) {
      sent(saveId);
      noteSave(err, saveId, sentAt);
      err.toldOf = told;
      if (at && !unsure(err) && !err.unknown) wake(at);
      throw err;
    });
  }
  function noteSave(err, id, at) {
    if (!err || err.saveId) return;
    err.saveId = id;
    err.sentAt = at;
    if (err.changes && (err.unknown || doubted(err))) err.changes.forEach(function (ch) { doubtCount(ch, err); });
  }
  var sendingKey = "mtg-sending-" + deckId;
  function sendingNow() { try { var all = JSON.parse(sessionStorage.getItem(sendingKey) || "[]"); return Array.isArray(all) ? all : []; } catch (e) { return []; } }
  function keepSending(list) { try { if (list.length) sessionStorage.setItem(sendingKey, JSON.stringify(list)); else sessionStorage.removeItem(sendingKey); } catch (e) {  } }
  function sending(id, at, names) { keepSending(sendingNow().concat({ id: id, at: at, names: names })); }
  function sent(id) { keepSending(sendingNow().filter(function (s) { return s.id !== id; })); }
  function finishSending() {
    var left = sendingNow();
    keepSending([]);
    left.forEach(function (s) {
      Fetch.saveState(s.id, s.at).then(function (found) {
        if (found.state === "absent") return;
        lookAgain(function () { return s.names ? readRows(s.names) : Fetch.tries(customRead); }, function (d) {
          if (s.names) { drawRows(d.rows, s.names, s.names); drawStats(d); } else customDraw(d);
          if (menu && !menuCard.isConnected) closeMenu();
        });
      }, function () {  });
    });
  }
  function awaitApply(pid, changes, undoChanges, opts) {
    var names = namesOf(changes), missed = 0;
    return new Promise(function (resolve, reject) {
      var refresh = function (p) {
        readRows(names).then(function (r) {
          if (p.state === "applied") {
            r.applied = true; r.proposal_id = pid; r.snapshot_id = p.snapshot_id;
            applyAnswer(r, changes, undoChanges, opts.replay, opts.note, opts.warnings, opts.group);
            resolve(r);
            return;
          }
          var failed = new Error((p.result && p.result.detail) || "The change could not be saved.");
          failed.answer = r;
          reject(failed);
        }, function (err) { reject(lostAfter(err)); });
      };
      var lostAfter = function (err) {
        var out = err instanceof Error ? err : new Error("The gateway's answer could not be read.");
        out.lost = true;
        return out;
      };
      (function look() {
        setTimeout(function () {
          Fetch.json("/api/v1/proposals/" + enc(pid), { cache: "no-store" }).then(function (p) {
            if (!p || !p.ok) { reject(lostAfter(null)); return; }
            missed = 0;
            if (p.state === "applying" || p.state === "pending") { look(); return; }
            refresh(p);
          }, function (err) {
            if ((err && err.signedOut) || ++missed > SAVING_TRIES) reject(lostAfter(err)); else look();
          });
        }, 2000);
      })();
    });
  }
  function showError(err, tail, more, say) {
    if (err && err.cancelled) return;
    var truth = truthText((err && err.changes) || [], err);
    say = say || toast;
    if (truth) { say(truth + (tail || ""), { warn: true, sticky: true, actions: more || [] }); return; }
    var acts = err && err.signedOut && !err.unknown ? [signInAction()] : err && err.unknown ? unknownActions(err) : [];
    say(((err && err.message) || "The change could not be saved.") + (tail || ""), { error: true, actions: acts.concat(more || []) });
  }

  var customUrl = "/api/v1/decks/" + enc(deckId) + "/custom_cards";
  var customQueue = Promise.resolve();
  var customSteps = [], customOpen = 0;
  var CUSTOM_LOCK = "Not for custom cards (Archidekt doesn't keep default categories for them).";
  var CUSTOM_PICK = "Custom cards are changed one at a time, from their own menu.";
  function isCustom(card) { return !!card && card.hasAttribute("data-custom-id"); }
  function customIdOf(card) { return parseInt(card.getAttribute("data-custom-id"), 10); }
  function customPost(changes, pid, version, about) {
    saves++;
    var body = pid ? { proposal_id: pid, version: version } : { changes: changes, confirmed: false };
    var saveId = Fetch.saveId(), sentAt = Date.now();
    sending(saveId, sentAt, null);
    return post(customUrl, body, saveId).then(function (d) {
      if (d.ok && d.applied) return d;
      if (d.ok && d.needs_confirm) {
        return askConfirm(d.why, d.proposal_id, about).then(function (yes) {
          if (!yes) { var c = new Error("Nothing was changed."); c.cancelled = true; throw c; }
          return customPost(changes, d.proposal_id, d.version, about);
        });
      }
      if (d.ok && d.status === 202 && d.proposal_id) {
        var see = el("a", "btn", "Review page");
        see.href = "/proposals/" + enc(d.proposal_id);
        toast("Still saving on Archidekt; the review page shows how far it got.", { sticky: true, keep: true, actions: [see] });
        return d;
      }
      if (d.ok && d.proposal_id) { leavingNow = true; location.href = "/proposals/" + enc(d.proposal_id); return d; }
      var failed = Object.assign(new Error(d.message || "The change could not be saved."), { code: d.error || "" });
      if (!pid && failed.code === "invalid" && changes[0].back) return Fetch.tries(customRead).then(function (now) {
        if (!now.custom_rows.some(function (r) { return r.custom_card_id === changes[0].custom_card_id; })) throw failed;
        now.applied = now.there = true;
        return now;
      }, function () { throw failed; });
      if (pid || !isSo(failed, changes)) throw failed;
      return Fetch.tries(customRead).then(function (now) { now.applied = true; return now; }, function () { return { ok: true, applied: true }; });
    }, function (err) {
      if (!err || !err.lost || err.settled) throw err;
      return customSettle(saveId, sentAt, err).catch(function (left) {
        if (pid && !left.unsure) rejectProposal(pid);
        throw left;
      });
    }).then(function (d) { sent(saveId); return d; }, function (err) { sent(saveId); noteSave(err, saveId, sentAt); throw err; });
  }
  function customSettle(saveId, sentAt, err) {
    return settle(saveId, sentAt, err, function () {
      return Fetch.tries(customRead);
    }).then(function (d) { d.applied = true; return d; });
  }
  var CUSTOM_PARTS = {
    copies: { now: qtyOf, draw: setQty, row: function (r) { return r.qty; } },
    place: {
      now: spotOf, draw: function (card, spot) { putBack(card, spot); },
      row: function (r, card, spot) {
        var cat = (r.categories && r.categories[0]) || "";
        return cat ? spotIn(spot, cat, r.categories, excluded.indexOf(cat) >= 0 ? "side" : "main", card) : spot;
      }
    },
    tag: {
      now: function (card) { return card.getAttribute("data-label") || ""; }, draw: setLabel,
      row: function (r, card, was) { return r.label === undefined ? was : r.label || ""; }
    },
    value: {
      now: function (card) { return card.getAttribute("data-mv"); }, draw: setManaValue,
      row: function (r, card, was) { return r.mana_value === undefined ? was : r.mana_value; }
    }
  };
  function customHold(card, part) {
    var held = holdConfirmed(card, "Custom " + part, function () { return CUSTOM_PARTS[part].now(card); });
    held.part = part;
    return held;
  }
  function customLetGo(held, asShown) {
    releaseConfirmed(held);
    if (held.open || held.gone || asShown) return;
    var part = CUSTOM_PARTS[held.part];
    if (held.card.isConnected && sameState(part.now(held.card), held.state)) return;
    part.draw(held.card, held.state);
    refreshStacks();
  }
  var customDoubts = Object.create(null);
  function customDraw(d) {
    var rows = d.custom_rows;
    if (!rows) return;
    customDoubts = Object.create(null);
    var held = confirmed.filter(function (c) { return !!c.part; });
    var all = $$(".c[data-custom-id], .row[data-custom-id]", cards);
    held.forEach(function (c) { if (all.indexOf(c.card) < 0) all.push(c.card); });
    all.forEach(function (card) {
      var id = card.getAttribute("data-custom-id");
      var r = rows.filter(function (x) { return String(x.custom_card_id) === id; })[0];
      var mine = held.filter(function (c) { return c.card === card; });
      mine.forEach(function (c) { c.gone = !r; c.unsure = false; });
      if (!r) { card.remove(); return; }
      if (r.relation_id !== null && r.relation_id !== undefined) card.setAttribute("data-rel", String(r.relation_id));
      Object.keys(CUSTOM_PARTS).forEach(function (name) {
        var part = CUSTOM_PARTS[name], c = mine.filter(function (x) { return x.part === name; })[0];
        if (c) c.state = part.row(r, card, c.state);
        else if (card.isConnected) {
          var was = part.now(card), now = part.row(r, card, was);
          if (now !== was) part.draw(card, now);
        }
      });
    });
    refreshStacks();
    drawStats(d);
    if (menu && !menuCard.isConnected) closeMenu();
  }
  function formBox(card, title, form, id, save, others) {
    var Box = window.MtgBox;
    form.id = id;
    save.setAttribute("form", id);
    return Box.open({ title: title, body: form, actions: [Box.button("Cancel", "btn", null, { cancel: true })].concat(others, save), returnFocus: card });
  }
  function boxField(label, input) {
    var wrap = el("div", "field"), lab = el("label", "", label);
    lab.htmlFor = input.id;
    wrap.appendChild(lab);
    wrap.appendChild(input);
    return wrap;
  }
  function customTagForm(card) {
    var name = card.getAttribute("data-card") || "";
    var was = card.getAttribute("data-label") || "";
    var cur = splitLabel(was);
    var form = el("form", "mvform");
    form.noValidate = true;
    var input = el("input", "");
    input.type = "text"; input.maxLength = 40; input.placeholder = "e.g. Have"; input.id = "ct-input";
    input.setAttribute("list", "deck-tags-custom");
    input.value = cur.name;
    var known = el("datalist");
    known.id = "deck-tags-custom";
    var seen = Object.create(null);
    $$("[data-label]", cards).forEach(function (c) {
      var t = splitLabel(c.getAttribute("data-label"));
      if (!t.name || seen[t.name]) return;
      seen[t.name] = t.colour || "#656565";
      var o = el("option"); o.value = t.name; known.appendChild(o);
    });
    var colour = el("input", "");
    colour.type = "color"; colour.id = "ct-colour";
    colour.value = cur.colour || "#37d67a";
    input.addEventListener("input", function () { box.note(""); if (seen[input.value.trim()]) colour.value = seen[input.value.trim()]; });
    var hint = el("p", "muted small", "Archidekt's color tag on this card, in this deck only.");
    var save = window.MtgBox.button("Apply tag", "primary", null, { icon: "tag" }); save.type = "submit";
    var off = window.MtgBox.button("Take tag off", "btn");
    [boxField("Tag name", input), known, boxField("Color", colour), hint].forEach(function (n) { form.appendChild(n); });
    var box = formBox(card, "Color tag of " + name, form, "ct-form", save, cur.name ? [off] : []);
    var send = function (label) {
      var held = customHold(card, "tag");
      setLabel(card, label);
      box.close();
      var t = splitLabel(label);
      customSave(card, [{ action: "set_quantity", custom_card_id: customIdOf(card), label: label }],
        (t.name ? "Tagging " + name + " " + t.name + "…" : "Taking the tag off " + name + "…"),
        [{ held: held, to: label }]
      ).then(function (d) { if (d.applied) toast(t.name ? "Tagged " + name + " " + t.name + "." : "Tag taken off " + name + "."); }, function () {  });
    };
    form.addEventListener("submit", function (e) {
      stop(e);
      var v = input.value.trim();
      if (!v || v.indexOf(",") >= 0) { box.fieldError(input, "A tag needs a name, without commas."); return; }
      var label = v + "," + colour.value.toLowerCase();
      if (label === was.toLowerCase()) { box.close(); return; }
      send(label);
    });
    off.addEventListener("click", function (e) { stop(e); send(""); });
    input.focus();
    input.select();
  }
  function customGone(card, part, err, asked) {
    var id = customIdOf(card);
    lookAgain(function () { return Fetch.tries(customRead); }, function (d) {
      if (!card.isConnected || d.custom_rows.some(function (r) { return r.custom_card_id === id; })) return;
      customDraw(d);
      correctFault(part, err.message + " This is what the deck shows now.");
    });
  }
  function customRead() {
    return api(customUrl, { refresh: true }).then(function (d) {
      if (!d.ok || !d.custom_rows) throw new Error(d.message || "The deck could not be read.");
      return d;
    });
  }
  function customCount(held, id) {
    return Fetch.tries(customRead).then(function (d) {
      var row = d.custom_rows.filter(function (r) { return r.custom_card_id === id; })[0];
      return (!row || row.qty === held.state ? Promise.resolve(true) : wasOurs(customDoubts[id], row.qty)).then(function (ours) {
        if (ours) delete customDoubts[id];
        if (ours && row) held.state = row.qty;
        held.unsure = false;
      });
    }, function (why) {
      throw Object.assign(new Error(unknownText()), { unknown: true, signedOut: !!(why && why.signedOut) });
    });
  }
  function customSave(card, changes, saying, parts, undo, by) {
    savingNote(saying, false, card, "Custom");
    var asked = ++tick;
    var about = { name: card.getAttribute("data-card") || "", cat: catOf(card), custom: true };
    var named = renames.length;
    var needed = function () {
      return !parts.length || parts.some(function (p) { return p.gone || p.held.gone || p.held.unsure || !sameState(p.held.state, p.to); });
    };
    var run = function () {
      return idle().then(function () {
        catsNow(changes, named);
        named = renames.length;
        var id = changes[0].custom_card_id, doubt = parts.filter(function (p) { return (by || p.gone && p.held.part === "copies") && (p.held.unsure || customDoubts[id]); })[0];
        if (!doubt || !id) return null;
        var asShown = by && !doubt.held.unsure;
        return customCount(doubt.held, id).then(function () { if (asShown) by = changes[0].quantity - doubt.held.state; });
      }).then(function () {
        if (by || by === 0) {
          changes[0].seen = Number(parts[0].held.state);
          changes[0].quantity = parts[0].to = Math.max(1, Math.min(99, changes[0].seen + by));
        }
        parts.forEach(function (p) { if (p.gone && p.held.part === "copies") changes[0].seen = p.held.state; });
        return needed() ? customPost(changes, null, null, about) : { ok: true, applied: false, same: true };
      });
    };
    var p = customQueue.then(run, run);
    customOpen++;
    var over = function () { customOpen--; };
    customQueue = p.then(over, over);
    return p.then(function (d) {
      dropSavingNote(card, "Custom");
      if (!d.same) parts.forEach(function (p) {
        p.held.unsure = !d.applied;
        if (p.gone) p.held.gone = true; else p.held.state = p.to;
      });
      if (d.applied) customDraw(d);
      parts.forEach(function (p) { customLetGo(p.held, !d.applied && !d.same); });
      return d;
    }, function (err) {
      dropSavingNote(card, "Custom");
      if (err && err.answer) customDraw(err.answer);
      if (err && (err.unknown || doubted(err))) {
        var key = changes[0].custom_card_id;
        customDoubts[key] = customDoubts[key] || [];
        if (err.saveId && changes[0].quantity !== undefined) addDoubt(customDoubts, key, changes[0].quantity, err);
        parts.forEach(function (p) { p.held.unsure = true; });
      }
      parts.forEach(function (p) { customLetGo(p.held); });
      if (err && err.cancelled) { putAway(); throw err; }
      if (err && err.unknown) faultToast(unknownText("", [], about.name), { error: true, actions: unknownActions(err), changes: [cardOf(card)] });
      else if (err && err.answer) faultToast(SHOWN_NOW, { changes: [cardOf(card)] });
      else {
        var part = faultToast(notSavedText("Change to " + about.name, err) + (doubted(err) && card.isConnected ? " The page shows it as before." : ""), { error: true, actions: (err && err.signedOut ? [signInAction()] : []).concat(undo || []), changes: [cardOf(card)] });
        if (err && err.lost && changes[0].action !== "add") customGone(card, part, err, asked);
        if (err && err.code === "invalid" && changes[0].seen) lookAgain(function () { return Fetch.tries(customRead); }, customDraw);
      }
      throw err;
    });
  }
  function sameSpot(a, b) {
    if (a && a.spot) return sameState(a.spot, b.spot);
    if (a && a.set !== undefined) return a.set === b.set && a.finish === b.finish;
    return String(a) === String(b);
  }
  function sameState(a, b) {
    return a && b && a.attrs && b.attrs ? a.attrs.join("\n") === b.attrs.join("\n") : String(a) === String(b);
  }
  function customStep(card, delta) {
    var name = card.getAttribute("data-card");
    var s = customSteps.filter(function (x) { return x.card === card; })[0];
    var q = (s ? s.shown : qtyOf(card)) + delta;
    if (q <= 0) { customRemove(card); return; }
    if (delta > 0 && q > MOST) return;
    if (!s) { s = { card: card, shown: q, saved: qtyOf(card), timer: 0, held: customHold(card, "copies") }; customSteps.push(s); }
    s.shown = q;
    setQty(card, q);
    refreshStacks();
    savingNote("Saving " + name + ": " + copies(q) + "…", false, card, "Custom");
    clearTimeout(s.timer);
    s.timer = setTimeout(function () {
      var i = customSteps.indexOf(s);
      if (i >= 0) customSteps.splice(i, 1);
      if (s.shown === s.saved || !card.isConnected) { customLetGo(s.held); dropSavingNote(card, "Custom"); return; }
      var parts = [{ held: s.held, to: s.shown }];
      customSave(card, [{ action: "set_quantity", custom_card_id: customIdOf(card), quantity: s.shown, seen: s.saved }],
        "Saving " + name + ": " + copies(s.shown) + "…",
        parts, null, s.shown - s.saved
      ).then(function (d) {
        var row = (d.custom_rows || []).filter(function (r) { return r.custom_card_id === customIdOf(card); })[0];
        if (d.applied) toast("Saved " + name + ": " + copies(row ? row.qty : parts[0].to) + ".");
        else if (d.same) toast(shows(name, parts[0].to) + " already; nothing was sent.");
      }, function () {  });
    }, 400);
  }
  function customMove(card, to, target) {
    var name = card.getAttribute("data-card");
    var held = customHold(card, "place");
    var zone = excluded.indexOf(to) >= 0 ? "side" : "main";
    card.setAttribute("data-cat", to);
    card.removeAttribute("data-allcats");
    card.setAttribute("data-zone", zone);
    card.classList.toggle("side", zone === "side" && card.classList.contains("row"));
    target = target || (byCategory ? ensureStack(to) : null);
    var focused = document.activeElement === card;
    if (target) $(".cards, .rows", target).appendChild(card);
    if (focused) card.focus();
    refreshStacks();
    customSave(card, [{ action: "set_quantity", custom_card_id: customIdOf(card), category: to }],
      "Moving " + name + " to " + to + "…",
      [{ held: held, to: spotOf(card) }]
    ).then(function (d) { if (d.applied) toast("Moved " + name + " to " + to + "."); }, function () {  });
  }
  function customRemove(card) {
    var name = card.getAttribute("data-card"), id = customIdOf(card);
    var s = customSteps.filter(function (x) { return x.card === card; })[0];
    var count = customHold(card, "copies"), place = customHold(card, "place");
    var by = s ? s.shown - s.saved : 0, tag = card.getAttribute("data-label") || "", value = card.getAttribute("data-mv");
    if (s) { clearTimeout(s.timer); customSteps.splice(customSteps.indexOf(s), 1); releaseConfirmed(s.held); }
    var near = card.closest(".stack");
    card.remove();
    refreshStacks();
    closeMenu();
    closeViewer();
    if (!document.activeElement || document.activeElement === document.body) focusNear(near);
    customSave(card, [{ action: "remove", custom_card_id: id }], "Removing " + name + "…",
      [{ held: place, gone: true }, { held: count, gone: true }]
    ).then(function (d) {
      if (!d.applied) return;
      var spot = place.state, had = (d.removed || []).filter(function (r) { return String(r.custom_card_id) === String(id); })[0];
      var qty = Math.max(1, Math.min(99, (had ? had.qty : count.state) + by)), cats = had ? had.categories || [] : catsAt(spot.attrs), cat = cats[0] || "";
      if (had) { tag = had.label || ""; value = had.mana_value; }
      var undo = el("button", "btn", "Undo");
      undo.type = "button";
      undo.setAttribute("data-once", "");
      var offer = function () { toast("Removed " + name + ".", { actions: [undo], once: [undo] }); };
      var bring = function (r) {
        var st = (cat && byCategory && (ensureStack(cat) || stackByName(cat))) || (spot.stack && spot.stack.isConnected ? spot.stack : null) || $(".stack", cards);
        if (st) { $(".cards, .rows", st).appendChild(card); putBack(card, spot, true); }
        customDraw(r);
      };
      undo.addEventListener("click", function () {
        undo.disabled = true;
        var ch = { action: "add", custom_card_id: id, quantity: qty, back: true }, look = splitLabel(tag);
        if (cat) { ch.category = cat; ch.categories = cats; }
        tagBack(ch, look);
        if (value !== null && value !== undefined && value !== "") ch.mana_value = Number(value);
        customSave(card, [ch], "Adding " + name + " back…", [], [undo]).then(function (r) {
          if (!r.applied) return;
          bring(r);
          toast(r.there ? name + " is in the deck already; nothing was changed." : name + " is back in " + (cat || "the deck") + ".");
        }, function (err) {
          undo.disabled = false;
          if (err && err.answer) bring(err.answer);
          if (err && err.cancelled) offer();
        });
      });
      offer();
    }, function () {  });
  }
  function customItems(m, card, name) {
    var edits = own && deckId;
    menuHead(m, card, name, edits ? customStep : null);
    m.appendChild(menuItem("Open card", "eye", function () { closeMenu(); openViewer(card); }));
    if (!edits) {
      if (window.MtgMenu) m.appendChild(menuItem("Copy name", "copy", function () { closeMenu(); window.MtgMenu.copyAndSay(name, "Name copied."); }));
      return;
    }
    moveToItems(m, card, customMove);
    m.appendChild(menuItem("Color tag…", "tag", function () { closeMenu(); customTagForm(card); }));
    var more = [menuItem("Mana value…", "edit", function () { closeMenu(); manaValueForm(card); })];
    if (window.MtgMenu) more.push(menuItem("Copy name", "copy", function () { closeMenu(); window.MtgMenu.copyAndSay(name, "Name copied."); }));
    appendGroup(m, "More", more, narrow());
    m.appendChild(el("div", "sep"));
    m.appendChild(menuItem(removeLabel(card), "x", function () { customRemove(card); }, "danger"));
  }

  function pictureGone(img) {
    var card = img.closest(".c.custom, .row.custom");
    if (!card) return;
    var tile = img.nextElementSibling;
    if (tile && tile.classList.contains("img-fallback")) tile.remove();
    if (img.classList.contains("art")) img.replaceWith(el("span", "art ph"));
    else img.remove();
    if (!$("img", card)) card.removeAttribute("data-img");
  }
  cards.addEventListener("error", function (e) {
    var t = e.target;
    if (t && t.tagName === "IMG" && t.closest(".c.custom, .row.custom")) pictureGone(t);
  }, true);
  $$(".c.custom img, .row.custom img", cards).forEach(function (img) {
    if (img.complete && img.naturalWidth === 0 && img.currentSrc) pictureGone(img);
  });

  var bgQueue = Promise.resolve(), bgCount = 0, bgCards = [], renames = [];
  function catNow(name, since) { return renames.slice(since).reduce(function (n, r) { return n === r.from ? r.to : n; }, name); }
  function catsNow(changes, since) {
    changes.forEach(function (ch) {
      if (ch.category) ch.category = catNow(ch.category, since);
      if (ch.categories) ch.categories = ch.categories.map(function (n) { return catNow(n, since); });
    });
  }
  function planNow(plan, job) {
    var since = plan.asOf === undefined ? job.asOf : plan.asOf;
    catsNow(plan.changes, since);
    if (!job.card && plan.inverse) catsNow(plan.inverse, since);
    plan.asOf = renames.length;
  }
  function inverseNow(plan, job) { if (job.card && !job.card.isConnected && plan.inverse) catsNow(plan.inverse, job.asOf); }
  function categoryRenamed(from, to) {
    var since = renames.length;
    renames.push({ from: from, to: to });
    var copy = function (list) {
      if (!list) return list;
      var out = list.map(function (ch) { return Array.isArray(ch) ? copy(ch) : Object.assign({}, ch); });
      catsNow(out.filter(function (ch) { return !Array.isArray(ch); }), since);
      return out;
    };
    past.concat(future).forEach(function (entry) {
      entry.changes = copy(entry.changes);
      entry.inverse = copy(entry.inverse);
      entry.left = copy(entry.left);
      if (entry.filed) entry.filed = { changes: copy(entry.filed.changes), inverse: copy(entry.filed.inverse) };
    });
    pasteLists.concat(draftCats, keptCats).filter(function (list, i, all) { return all.indexOf(list) === i; }).forEach(function (list) {
      Object.keys(list.of).forEach(function (line) {
        list.of[line] = [].concat(list.of[line]).map(function (k) { return typeof k === "string" ? catNow(k, since) : { cat: catNow(k.cat, since), n: k.n }; });
      });
    });
    storePasted();
    if (addTo === from) { addTo = to; drawAddTo(); }
  }
  var qtySteps = [], addJobs = [];
  function bgBusy() { return bgCount > 0 || qtySteps.length > 0; }
  function waits(card) {
    return bgCards.indexOf(card) >= 0 || qtySteps.some(function (s) { return s.card === card && s.timer; });
  }
  function idle() {
    return new Promise(function (resolve) {
      (function check() { if (saving || histBusy) setTimeout(check, 100); else resolve(); })();
    });
  }
  var savingFor = null;
  function savingNote(text, later, card, what) {
    if (!later && what !== "Move") noteTouch([cardOf(card)], what);
    if (toastEl && $(".msg", toastEl).textContent === text && !toastEl.classList.contains("error")) {
      savingFor = { el: toastEl, card: card, what: what };
      return;
    }
    if (later && toastEl && !unreadNow() && (toastEl.classList.contains("error") || toastEl.getAttribute("role") === "alertdialog")) return;
    savingFor = { el: toast(text, { sticky: true }), card: card, what: what };
  }
  function dropSavingNote(card, what) {
    if (!savingFor || savingFor.card !== card || savingFor.what !== what) return;
    if (savingFor.el && savingFor.el === toastEl) { dismissToast(); goOn(); }
    else if (!savingFor.el && unreadNow()) showFaults(unread, unread.text);
  }
  var confirmed = [];
  function confirmedOf(card, what) {
    return confirmed.filter(function (o) { return o.card === card && o.what === what; })[0] || null;
  }
  function holdConfirmed(card, what, current) {
    var c = confirmedOf(card, what);
    if (!c) { c = { card: card, what: what, state: current(), gen: 0, open: 0, queued: 0 }; confirmed.push(c); }
    c.open++;
    return c;
  }
  function releaseConfirmed(c) {
    if (--c.open > 0) return;
    var i = confirmed.indexOf(c);
    if (i >= 0) confirmed.splice(i, 1);
  }
  function droppedNote(c, one, many) {
    var later = c.queued - 1;
    return later > 1 ? " " + many : later === 1 ? " " + one : "";
  }
  function aim(plan, job) {
    var card = job.card;
    if (!card) return;
    var zone = savedOf(card).zone;
    if (card.isConnected || leaving.indexOf(card) >= 0) {
      var rel = rowRel(card), ch = plan.changes[0];
      if (zone === "side" || ch.zone) ch.zone = zone;
      if (rel) ch.relation_id = rel;
      if (ch.action === "remove") delete ch.seen;
    }
    plan.other = !!job.row && relNow(job.row) !== rowRel(card);
    plan.gone = plan.other || !!job.by && missing.indexOf(card) >= 0;
    plan.short = plan.gone ? (savedRows(card.getAttribute("data-card"), zone).length ? "that row of it" : "it") + " is no longer in the deck" : "";
    if (job.by) {
      var saved = savedOf(card).qty;
      plan.changes[0].quantity = saved + job.by;
      plan.changes[0].seen = saved;
      if (!plan.gone) plan.short = saved + job.by < 1 ? "it would take " + copies(-job.by) + " off, and only " + saved + (saved === 1 ? " is" : " are") + " known to be in the deck" : "";
      plan.saying = countSaying(card, plan.changes[0].quantity);
    }
    plan.inverse = inverseFor(card, plan.changes[0]);
    if (plan.by && plan.inverse) { plan.inverse[0].quantity += plan.by; plan.inverse[0].by = plan.by; }
  }
  function adding(card) {
    if (isCustom(card)) return 0;
    var name = card.getAttribute("data-card"), face = frontFace(name), zone = savedOf(card).zone, n = 0;
    addJobs.forEach(function (job) {
      if (job.card === card) n += Math.max(0, job.by);
      (job.adds || []).concat(job.rest || []).forEach(function (ch) {
        if (frontFace(ch.card_name) === face && (ch.zone || "main") === zone && (ch.set_code || ch.finish ? growsRow(card, ch) : savedRows(name, zone)[0] === card)) n += ch.quantity || 1;
      });
    });
    return n;
  }
  function addsEnd(job) {
    if (addJobs.indexOf(job) < 0) return;
    addJobs.splice(addJobs.indexOf(job), 1);
    qtyLabels.forEach(function (l) { l.show(); });
  }
  function notSent(plan, job, again) {
    var err = new Error(plan.short);
    if (plan.gone) err.code = "not_found";
    if (!plan.other) { notSaved(plan, job, err, again); return null; }
    saving = true;
    return readRows(namesOf(plan.changes)).then(function (d) {
      err.message = "Change to " + job.card.getAttribute("data-card") + " not saved: " + plan.short + ".";
      err.gone = true;
      err.answer = d;
    }, function () {  }).then(function () { saving = false; notSaved(plan, job, err, again); });
  }
  function background(job) {
    if (job.adds) addJobs.push(job);
    if (job.card && !job.row) job.row = rowRel(job.card);
    job.asked = job.asked || ++tick;
    job.marks = [job.asked - 1, job.asked];
    job.asOf = renames.length;
    if (job.plan) job.plan.asOf = renames.length;
    if (job.chain) {
      job.chain.last = job;
      job.chain.marks = (job.chain.marks || []).concat(job.marks);
    }
    bgCount++;
    bgCards.push(job.card);
    syncHist();
    var done = function () { bgCount--; if (job.done) job.done(); addsEnd(job); dropMissing(job.card); syncHist(); };
    bgQueue = bgQueue.then(idle).then(function () {
      bgCards.splice(bgCards.indexOf(job.card), 1);
      var plan = job.start();
      if (!plan) { dropSavingNote(job.card, job.what); return null; }
      planNow(plan, job);
      aim(plan, job);
      inverseNow(plan, job);
      if (plan.short) return notSent(plan, job, false);
      savingNote(plan.saying, true, job.card, job.what);
      job.first = job.first || plan.changes.map(countBase);
      return saveEdit(plan.changes, plan.inverse, { note: plan.note, warnings: plan.warnings, backup: plan.backup, asked: job.asked }).then(function (d) { if (job.saved) job.saved(d); }, function (err) {
        notSaved(plan, job, err, false);
      });
    }).then(done, done);
  }
  var NO_RETRY = ["not_found", "unknown_cards", "invalid", "forbidden", "too_large", "not_linked"];
  function doubted(err) { return !!err && !!err.unsent && !err.lost && !err.signedOut; }
  function notSavedText(what, err) { return err && err.whole ? err.message : what + (doubted(err) ? ": " : " not saved: ") + whyNot(err) + "."; }
  function whyNot(err) {
    if (err && err.signedOut) return "you're signed out";
    if (doubted(err)) return "no connection, it is not known whether it was saved";
    if (err && err.noConnection && !err.lost) err = { message: Fetch.problem({ noConnection: true }).text, lost: true };
    if (err && err.lost) return err.message.charAt(0).toLowerCase() + err.message.slice(1).replace(/; /, ", ").replace(/\.$/, "");
    if (!err || !err.message) return "the change could not be saved";
    return err.message.replace(/\.$/, "");
  }
  function drawTruth(changes, err) {
    var before = lookOf(changes);
    drawRows(err.answer.rows, namesOf(changes), addsOf(changes));
    drawStats(err.answer);
    if (menu && !menuCard.isConnected) closeMenu();
    if (err.unsure) return true;
    var took = landed(changes, err.answer.rows);
    return took === null ? lookOf(changes) !== before : took;
  }
  function truthText(changes, err) {
    if (!err || !err.answer) return "";
    var seen = drawTruth(changes, err);
    if (err.gone) return err.message + " This is what the deck shows now.";
    if (seen) return err.lost ? SHOWN_NOW : "Archidekt didn't answer in time; this is what the deck shows now.";
    return changes.length > 1 ? SOME_SAVED : "";
  }
  var countDoubts = Object.create(null);
  function addDoubt(all, key, n, err) { (all[key] = all[key] || []).push({ n: n, id: err.saveId, at: err.sentAt }); }
  function doubtCount(ch, err) { if (ch.action === "set_quantity" && ch.relation_id) addDoubt(countDoubts, relNow(ch.relation_id), ch.quantity, err); }
  function wasOurs(list, n) {
    return Promise.all((list || []).filter(function (s) { return s.n === n; }).map(function (s) {
      return Fetch.saveState(s.id, s.at).then(function (found) { return found.state !== "absent"; }, function () { return true; });
    })).then(function (all) { return all.some(Boolean); });
  }
  function recounted(changes, inverse, rows) {
    if (changes.length > 1 && changes.some(function (ch) { return ch.action !== "remove"; })) return Promise.resolve(null);
    var asks = [];
    var sure = changes.every(function (ch) {
      var row = rowOf(ch, rows);
      if (!row || ch.seen === undefined || ch.action !== "remove" && ch.action !== "set_quantity") return false;
      if (row.qty === ch.seen) return true;
      asks.push(wasOurs(countDoubts[relNow(ch.relation_id)], row.qty));
      return true;
    });
    if (!sure || !asks.length) return Promise.resolve(null);
    var now = function (ch) { return Object.assign({}, ch, { seen: rowOf(ch, rows).qty }); };
    var fresh = { changes: changes.map(now), inverse: inverse && inverse.map(function (inv, i) { return inv.action === "set_quantity" && changes[i] ? Object.assign({}, inv, { quantity: rowOf(changes[i], rows).qty }) : inv; }) };
    return Promise.all(asks).then(function (ours) { return ours.every(Boolean) ? fresh : null; });
  }
  function notSaved(plan, job, err, again) {
    if (!err || !err.notSent) job.may = true;
    if (err && (err.unsure || err.unknown || err.answer)) job.unclear = true;
    if (err) plan.told = err.toldOf;
    var inPart = !!(err && err.answer) && plan.changes.length > 1;
    var unsure = inPart || !!(err && err.unsure);
    var doubt = doubted(err);
    if (doubt) {
      job.doubt = job.unclear = true;
    }
    var back = doubt && job.unsure ? job.unsure() : again && !unsure ? "" : (unsure && job.unsure ? job.unsure : again ? function () { return ""; } : job.undo)();
    if (again && !unsure && !(doubt && job.unsure) && job.still) job.still();
    var mine = plan.changes.concat(job.rest || [], job.card ? { card: job.card } : []);
    var tell = function (text, opts) { opts.changes = mine; opts.many = plan.changes.length + (job.rest || []).length > 1; opts.held = job.held; opts.what = job.what; opts.asked = job.asked; return faultToast(text, opts); };
    if (err && err.cancelled) { forget(mine, job.what, job.marks); putAway(); return; }
    if (err && err.unknown) {
      tell(unknownText(job.what, plan.changes) + (job.unsure && back ? " " + back : ""), { error: true, actions: unknownActions(err) });
      return;
    }
    var truth = truthText(plan.changes, err);
    if (truth) { tell(truth + (job.unsure && back ? " " + back : ""), {}); return; }
    var last = !again && job.chain ? job.chain.last : null;
    if (last && last !== job && !sameSpot(last.to, job.chain.state)) {
      plan = last.plan;
      if (last.finish) plan.changes[0].finish = last.finish;
      job.asked = last.asked;
      job.marks = job.chain.marks.filter(function (at) { return at >= job.marks[0]; });
    }
    forget(mine, job.what, job.marks);
    var late = function () { return overtaken(mine, job.what, job.asked); };
    var asBefore = doubt && (!job.unsure || !back);
    if (!back && job.named) back = job.named();
    var added = job.what === "Quantity" && touches.some(function (t) { return t.what === "Add" && t.at > job.marks[0] && sameCard(mine[0], t.change); });
    dropMissing(job.card);
    if (job.card && (added || !job.card.isConnected || missing.indexOf(job.card) >= 0)) back = "";
    var plain = notSavedText(job.card ? "Change to " + job.card.getAttribute("data-card") : job.what, err);
    if (back && asBefore) back = "The page shows " + (job.card ? job.card.getAttribute("data-card") : "the deck") + " as before; Try again never saves it twice.";
    var said = back ? notSavedText(job.what, err) + " " + back : plain;
    if (err && err.signedOut) { tell(said, { error: true, actions: [signInAction()] }); return; }
    if (err && NO_RETRY.indexOf(err.code) >= 0) {
      var acts = [];
      var wanted = (plan.changes || []).filter(function (ch) { return ch.action === "add"; })[0];
      if (wanted && (err.code === "not_found" || err.code === "unknown_cards")) {
        var find = el("a", "btn", "Search cards");
        find.href = "/cards?q=" + enc(wanted.card_name);
        acts.push(find);
      }
      tell(said, { error: true, actions: acts });
      return;
    }
    var part = tell(said, { error: true, retry: function () { sendAgain(plan, job); } });
    if (!err || !err.lost || plan.changes.some(function (ch) { return ch.action === "add"; })) return;
    lookAgain(function () { return readRows(namesOf(plan.changes)); }, function (d) {
      if (plan.changes.every(function (ch) { return rowOf(ch, d.rows); })) return;
      if (late()) {
        if (plan.changes.every(function (ch) { return sameFace(d.rows, ch.card_name).length; })) return;
        if (plan.changes.every(function (ch) { return !rowsOf(ch.card_name, ch.zone === "side" ? "side" : "main").length; })) {
          if (job.card && back) correctFault(part, plain);
          return;
        }
      }
      drawTruth(plan.changes, { answer: d });
      correctFault(part, err.message + " This is what the deck shows now.");
    });
  }
  function lookAgain(read, then, times, end) {
    var busy = function () { return saving || histBusy || bgBusy(); };
    var from = saves;
    read().then(function (d) {
      if (saves === from && !busy()) { then(d); return; }
      if (times === 1) { if (end) end(); return; }
      idle().then(function () { setTimeout(function () { lookAgain(read, then, (times || 6) - 1, end); }, 500); });
    }, function () {  });
  }
  function sameFace(rows, name) {
    return (rows || []).filter(function (r) { return frontFace(r.name) === frontFace(name); });
  }
  function rowOf(ch, rows) {
    return sameFace(rows, ch.card_name).filter(function (r) {
      return ch.relation_id ? String(r.relation_id) === String(ch.relation_id) : r.zone === (ch.zone === "side" ? "side" : "main");
    })[0] || null;
  }
  function landedOne(ch, rows) {
    var zone = ch.zone === "side" ? "side" : "main", same = sameFace(rows, ch.card_name), row = rowOf(ch, rows);
    var low = function (v) { return String(v || "").toLowerCase(); };
    var num = function (v) { return v === null || v === undefined ? null : Number(v); };
    if (ch.action === "remove") return !row;
    if (ch.action === "set_category" && !ch.relation_id) {
      var filed = function (r) { return (r.categories || [])[0] === ch.category; };
      return same.some(filed) && !same.some(function (r) { return r.zone === zone && !filed(r); });
    }
    if (ch.action === "add") return !!row;
    if (!row) return ch.relation_id ? null : false;
    if (ch.action === "set_quantity") return row.qty === ch.quantity;
    if (ch.action === "set_category") return (row.categories || [])[0] === ch.category;
    if (ch.action === "set_finish") return low(row.finish) === low(ch.finish);
    if (ch.action === "set_printing") return low(row.set_code) === low(ch.set_code) && String(row.collector_number) === String(ch.collector_number);
    if (ch.action === "set_label") {
      var has = splitLabel(row.label), want = splitLabel(ch.label), colour = String(ch.color || want.colour).toLowerCase();
      return has.name === want.name && (want.name && !colour || tagColour(has) === (colour || "#656565"));
    }
    if (ch.action === "set_mana_value") return num(row.mana_value) === num(ch.mana_value);
    return null;
  }
  function landed(changes, rows) {
    var each = changes.map(function (ch) { return landedOne(ch, rows); });
    return each.indexOf(false) >= 0 ? false : each.indexOf(null) >= 0 ? null : true;
  }
  var LOOK_ATTRS = ["data-qty", "data-zone", "data-cat", "data-allcats", "data-notes", "data-finish", "data-set",
    "data-label", "data-mv", "data-companion", "data-flipped"];
  var LOOK_OF = {
    remove: [], add: ["data-qty"], set_quantity: ["data-qty"], set_category: ["data-cat", "data-zone"],
    set_finish: ["data-finish"], set_printing: ["data-set", "data-finish"], set_label: ["data-label"],
    set_mana_value: ["data-mv"], set_companion: ["data-companion"], set_back_face: ["data-flipped"]
  };
  function lookOf(changes) {
    return changes.map(function (ch) {
      var face = frontFace(ch.card_name), attrs = LOOK_OF[ch.action] || LOOK_ATTRS;
      return $$(".c, .row", cards).filter(function (c) { return frontFace(c.getAttribute("data-card")) === face; })
        .map(function (c) { return [zoneOf(c)].concat(attrs.map(function (a) { return c.getAttribute(a); })).join("\u0001"); }).join("\n");
    }).join("\n\n");
  }
  var quickForm = own ? $("form.quick") : null;
  var quickInput = quickForm ? $("#quick", quickForm) : null;
  var PRIMARY_TYPES = ["Creature", "Planeswalker", "Battle", "Instant", "Sorcery", "Artifact", "Enchantment", "Land"];
  var NEW_CAT = "\u0000new";
  var summaries = Object.create(null);
  var addTo = "";
  function needName(input, need) { window.MtgSuggest.needName(input, need); }
  function fold(name) { return String(name || "").trim().toLowerCase(); }
  function typeCategory(typeLine) {
    var words = String(typeLine || "").split(" // ")[0].split(/\s[—-]\s/)[0].toLowerCase().split(/\s+/);
    for (var i = 0; i < PRIMARY_TYPES.length; i++) if (words.indexOf(PRIMARY_TYPES[i].toLowerCase()) >= 0) return PRIMARY_TYPES[i];
    return "Other";
  }
  function splitQty(raw) {
    var m = /^\s*([-−+]?\d[\d.,]*)\s*[xX×]?\s+(.+)$/.exec(raw || "");
    if (!m) return { qty: 1, name: String(raw || "").trim() };
    var whole = /^\d{1,2}$/.test(m[1]) && parseInt(m[1], 10) > 0;
    return { qty: whole ? parseInt(m[1], 10) : 0, name: whole ? m[2].trim() : String(raw).trim(), number: m[1] };
  }
  var lastSetKey = "mtg-lastset-" + deckId;
  function lastSet() { try { return localStorage.getItem(lastSetKey) || ""; } catch (e) { return ""; } }
  function rememberSet(code) { try { if (code) localStorage.setItem(lastSetKey, code); } catch (e) {  } }
  function addCategories() {
    var names = deckCats.slice();
    $$(".stack", cards).forEach(function (st) { var n = st.getAttribute("data-group"); if (byCategory && n && names.indexOf(n) < 0) names.push(n); });
    if (names.indexOf(sideCat) < 0) names.push(sideCat);
    return names;
  }
  function isSide(cat) { return !!cat && (cat === sideCat || excluded.indexOf(cat) >= 0 || /^(sideboard|maybeboard)$/i.test(cat)); }
  function savedRows(name, zone) {
    var face = frontFace(name);
    return $$(".c, .row", cards).concat(leaving).filter(function (c, i, all) {
      return all.indexOf(c) === i && !isCustom(c) && missing.indexOf(c) < 0 && frontFace(c.getAttribute("data-card")) === face && savedOf(c).zone === zone;
    });
  }
  function rowsOf(name, zone) {
    var face = frontFace(name);
    return $$(".c, .row", cards).filter(function (c) { return zoneOf(c) === zone && frontFace(c.getAttribute("data-card")) === face; });
  }
  function summaryOf(name) {
    var have = summaries[fold(name)];
    if (have) return Promise.resolve(have);
    return Fetch.json("/scan/api/peek?names=" + enc(name), {})
      .then(function (d) {
        if (d && d.ok === false) { var bad = new Error(d.message || "The card could not be looked up."); bad.code = d.error; throw bad; }
        var c = ((d && d.cards) || []).filter(function (x) { return x && x.name; })[0] || null;
        if (c) summaries[fold(name)] = c;
        return c;
      });
  }
  function bigPicture(small) { return small ? String(small).replace("/small/", "/normal/") : ""; }
  function categorySelect(id, typeCat, current) {
    var sel = el("select");
    sel.id = id;
    var auto = el("option", null, typeCat ? "Auto: " + typeCat : "Auto (by card type)");
    auto.value = "";
    sel.appendChild(auto);
    addCategories().forEach(function (n) {
      var o = el("option", null, isSide(n) ? n + " (not in the deck)" : n);
      o.value = n;
      sel.appendChild(o);
    });
    var nw = el("option", null, "New category…");
    nw.value = NEW_CAT;
    sel.appendChild(nw);
    sel.value = current && addCategories().indexOf(current) >= 0 ? current : "";
    return sel;
  }
  function askNewName(box, sel) {
    var words = "Give the new category a name, or pick another category.", field = sel.mtgNewField;
    if (!field) { box.note(words, true); return; }
    box.fieldError(field, words);
    field.parentNode.style.flexWrap = "wrap";
    field.style.flexBasis = "calc(100% - 2 * var(--ctl) - 1rem)";
    field.parentNode.querySelector(".field-err").style.cssText = "flex:1 1 100%;order:1;margin:0";
  }
  function newCategoryField(sel, onDone) {
    var wrap = sel.closest(".sel") || sel;
    var was = sel.getAttribute("data-was") || "";
    var field = el("input");
    field.type = "text";
    field.maxLength = 60;
    field.placeholder = "New category name";
    field.setAttribute("aria-label", "New category name");
    field.autocomplete = "off";
    var ok = el("button", "btn icon-only", "");
    ok.type = "button";
    ok.setAttribute("aria-label", "Use this category");
    ok.appendChild(icon("check"));
    var no = el("button", "btn icon-only", "");
    no.type = "button";
    no.setAttribute("aria-label", "Cancel");
    no.appendChild(icon("x"));
    var box = el("span", "newcat");
    box.appendChild(field); box.appendChild(ok); box.appendChild(no);
    sel.mtgNewField = field;
    var back = function (value) {
      sel.mtgNewField = null;
      box.replaceWith(wrap);
      if (value) {
        var o = el("option", null, value);
        o.value = value;
        sel.insertBefore(o, sel.lastElementChild);
      }
      sel.value = value || was;
      sel.setAttribute("data-was", sel.value);
      if (window.MtgSelect) window.MtgSelect.refresh(sel);
      if (onDone && value) onDone(sel.value);
      var btn = wrap.querySelector("button") || sel;
      btn.focus();
    };
    ok.addEventListener("click", function () { var v = field.value.trim().slice(0, 60); if (!v) { field.focus(); return; } back(v); });
    no.addEventListener("click", function () { back(""); });
    field.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); ok.click(); }
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); back(""); }
    });
    wrap.replaceWith(box);
    field.focus();
  }
  function catValue(sel) {
    if (sel.value !== NEW_CAT) return sel.value || "";
    var v = sel.mtgNewField ? sel.mtgNewField.value.trim().slice(0, 60) : "";
    return v || null;
  }
  function watchNewCategory(sel, onDone) {
    sel.setAttribute("data-was", sel.value);
    sel.addEventListener("change", function () {
      if (sel.value === NEW_CAT) newCategoryField(sel, onDone);
      else { sel.setAttribute("data-was", sel.value); if (onDone) onDone(sel.value); }
    });
  }
  function row(labelText, forId, control) {
    var r = el("div", "afrow");
    var l = el("label", null, labelText);
    if (forId) l.htmlFor = forId;
    r.appendChild(l);
    var c = el("div", "afctl");
    c.appendChild(control);
    r.appendChild(c);
    return r;
  }
  function printLabelOf(p) {
    return p && p.set_code ? String(p.set_code).toUpperCase() + " #" + p.collector_number : "Default printing";
  }

  function openPreview(name, qty, card) {
    var Box = window.MtgBox;
    if (!Box) return;
    var typeCat = card.type_line ? typeCategory(card.type_line) : "";
    var form = el("form", "addpreview");
    form.noValidate = true;
    var pic = el("div", "appic");
    var big = bigPicture(card.image_small);
    if (big) {
      var img = el("img");
      img.src = big;
      img.alt = name;
      img.width = 244; img.height = 340;
      pic.appendChild(img);
    } else pic.appendChild(el("div", "apph", name));
    form.appendChild(pic);
    var info = el("div", "apinfo");
    var head = el("p", "aphead");
    if (card.mana_cost && window.MtgMana) head.appendChild(window.MtgMana.mana(card.mana_cost));
    head.appendChild(el("span", "ty", card.type_line || ""));
    info.appendChild(head);
    var text = el("p", "aptext muted");
    info.appendChild(text);
    if (CardView && CardView.text) {
      CardView.text(name).then(function (t) {
        if (!t || t.failed) return;
        var words = t.text || (t.faces || []).map(function (f) { return f.text || ""; }).filter(Boolean).join("\n\n");
        if (words && window.MtgMana && window.MtgMana.symbolize) { text.textContent = ""; window.MtgMana.symbolize(words, text); }
        else text.textContent = words || "";
        if (t.price && !chosen) { price = t.price; showPrint(); }
      });
    }
    var main = rowsOf(name, "main"), side = rowsOf(name, "side");
    if (main.length || side.length) {
      var where = main.concat(side).map(function (c) { return qtyOf(c) + " in " + (stackOf(c) || catOf(c) || "the deck"); });
      info.appendChild(el("p", "notice aphave", "Already here: " + where.join(", ") + ". Adding raises that count, and the copies keep its category and finish; pick another printing to give them a row of their own."));
    }
    var count = Math.max(1, Math.min(99, qty || 1));
    var step = el("span", "ui-step apstep");
    step.setAttribute("role", "group");
    step.setAttribute("aria-label", "Copies to add");
    var minus = el("button", "btn icon-only", "−");
    minus.type = "button";
    var n = el("output", "n", String(count));
    n.id = "ap-qty";
    n.setAttribute("aria-live", "polite");
    var plus = el("button", "btn icon-only", "+");
    plus.type = "button";
    var relabel = function () {
      n.textContent = String(count);
      minus.disabled = count <= 1;
      plus.disabled = count >= 99;
      minus.setAttribute("aria-label", "One fewer: " + Math.max(1, count - 1));
      plus.setAttribute("aria-label", "One more: " + Math.min(99, count + 1));
    };
    minus.addEventListener("click", function () { count = Math.max(1, count - 1); relabel(); });
    plus.addEventListener("click", function () { count = Math.min(99, count + 1); relabel(); });
    relabel();
    step.appendChild(minus); step.appendChild(n); step.appendChild(plus);
    var fields = el("div", "apfields");
    fields.appendChild(row("Copies", null, step));
    var cat = categorySelect("ap-cat", typeCat, addTo);
    var catWrap = el("span", "sel");
    catWrap.appendChild(cat);
    watchNewCategory(cat);
    fields.appendChild(row("Category", "ap-cat", catWrap));
    var printing = card.set && card.collector_number ? { set_code: card.set, collector_number: String(card.collector_number) } : null;
    var picked = false, chosen = false, price = "";
    var printBtn = el("button", "btn apprint", "");
    printBtn.type = "button";
    printBtn.id = "ap-print";
    function showPrint() {
      printBtn.textContent = "";
      printBtn.appendChild(el("span", "pl", printLabelOf(printing) + (price ? " · $" + price : "")));
      printBtn.appendChild(el("span", "chg", "Change"));
      printBtn.setAttribute("aria-label", "Printing: " + printLabelOf(printing) + ". Change the printing");
    }
    showPrint();
    var remembered = lastSet().toLowerCase();
    var Pick = window.MtgPrintPick;
    if (remembered && card.oracle_id && Pick && Pick.pageFor && !(printing && String(printing.set_code).toLowerCase() === remembered)) {
      Pick.pageFor(card.oracle_id, {}, 1).then(function (res) {
        if (picked) return;
        var p = ((res && res.cards) || []).filter(function (x) { return String(x.set || "").toLowerCase() === remembered; })[0];
        if (p) { printing = { set_code: p.set, collector_number: String(p.collector_number) }; chosen = true; price = ""; showPrint(); }
      }).catch(function () {  });
    }
    var finish = el("select");
    finish.id = "ap-finish";
    [["", "Normal"], ["foil", "Foil"], ["etched", "Etched"]].forEach(function (f) { var o = el("option", null, f[1]); o.value = f[0]; finish.appendChild(o); });
    printBtn.addEventListener("click", function () {
      if (!Pick || !card.oracle_id) return;
      Pick.open({
        name: name, oracleId: card.oracle_id, pickLabel: "Use this printing", returnFocus: printBtn,
        finish: finish.value || "normal",
        onPick: function (p, how) {
          picked = true; chosen = true;
          printing = { set_code: p.set, collector_number: String(p.collector_number) };
          price = "";
          rememberSet(p.set || "");
          var f = how && how.finish ? String(how.finish).toLowerCase() : "";
          if (f === "foil" || f === "etched") finish.value = f; else if (f) finish.value = "";
          if (window.MtgSelect) window.MtgSelect.refresh(finish);
          showPrint();
        }
      });
    });
    if (!card.oracle_id || !Pick) printBtn.disabled = true;
    fields.appendChild(row("Printing", "ap-print", printBtn));
    var finWrap = el("span", "sel");
    finWrap.appendChild(finish);
    fields.appendChild(row("Finish", "ap-finish", finWrap));
    info.appendChild(fields);
    form.appendChild(info);
    var box = null;
    var addBtn = Box.button("Add to deck", "primary", null, { icon: "plus" });
    addBtn.type = "submit";
    addBtn.setAttribute("form", "ap-form");
    form.id = "ap-form";
    var sent = false;
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      if (sent) return;
      var category = catValue(cat);
      if (category === null) {
        askNewName(box, cat);
        return;
      }
      sent = true;
      var spec = { name: name, qty: count, category: category, zone: isSide(category) ? "side" : "main", printing: chosen ? printing : null, finish: finish.value };
      box.close();
      addOne(spec);
    });
    box = Box.open({
      title: name, label: "Add " + name, wide: true, body: form, returnFocus: quickInput,
      onClose: function () { if (!sent) quickInput.value = ""; },
      actions: [Box.button("Cancel", "btn", null, { cancel: true }), addBtn]
    });
    box.panel.classList.add("addbox-preview");
    setTimeout(function () { addBtn.focus(); }, 0);
  }

  function growsRow(row, ch) { return growsAs(savedOf(row), ch); }
  function growsAs(is, ch) {
    if (!ch.set_code) return !ch.finish || is.finish.toLowerCase() === String(ch.finish).toLowerCase();
    if (is.set.toUpperCase() !== (String(ch.set_code).toUpperCase() + " " + String(ch.collector_number || "")).trim()) return false;
    return is.finish.toLowerCase() === (ch.finish ? String(ch.finish).toLowerCase() : ch.foil === true ? "foil" : "normal");
  }
  function undoAdd(ch, had) {
    var inv = null;
    if (!had.length) inv = { action: "remove", card_name: ch.card_name };
    else if (had.length === 1 && growsRow(had[0], ch)) inv = { action: "set_quantity", card_name: had[0].getAttribute("data-card"), quantity: savedOf(had[0]).qty, relation_id: rowRel(had[0]) || undefined };
    if (inv && ch.zone === "side") inv.zone = "side";
    return inv;
  }
  function addedName(ch) { return (ch.quantity > 1 ? ch.quantity + "\u00a0× " : "") + ch.card_name; }
  function notAdded(changes) {
    var n = changes.reduce(function (t, ch) { return t + (ch.quantity || 1); }, 0);
    return (changes.length === 1 ? addedName(changes[0]) : n + " cards") + (n === 1 ? " wasn't added." : " weren't added.");
  }
  function addOne(spec) {
    var named = renames.length;
    noteTouch([{ action: "add", card_name: spec.name }]);
    background({
      card: null, what: "Add",
      adds: [{ card_name: spec.name, quantity: spec.qty, zone: spec.zone, set_code: spec.printing && spec.printing.set_code, collector_number: spec.printing && spec.printing.collector_number, finish: spec.finish }],
      start: function () {
        if (spec.category) spec.category = catNow(spec.category, named);
        named = renames.length;
        var ch = { action: "add", card_name: spec.name, quantity: spec.qty };
        if (spec.category) ch.category = spec.category;
        if (spec.zone === "side") ch.zone = "side";
        if (spec.printing && spec.printing.set_code) { ch.set_code = spec.printing.set_code; ch.collector_number = spec.printing.collector_number; }
        var had = savedRows(spec.name, spec.zone);
        if (spec.finish) ch.finish = spec.finish;
        else if (had.length && !had.some(function (c) { return savedOf(c).finish === "Normal"; })) ch.finish = "normal";
        var inv = undoAdd(ch, had);
        if (serverFiltered) inv = null;
        var what = (spec.qty > 1 ? spec.qty + "\u00a0× " : "") + spec.name;
        var ownRow = !had.length || !had.some(function (c) { return growsRow(c, ch); });
        return {
          changes: [ch], inverse: inv ? [inv] : [],
          asOf: named, saying: "Adding " + what + "…",
          note: "Added " + what + (spec.category && ownRow ? " to " + spec.category : "") + ". Snapshot kept under History."
        };
      },
      saved: function () {
        if (spec.printing && spec.printing.set_code) rememberSet(spec.printing.set_code);
        showAdded(spec.name, spec.zone);
      },
      undo: function () { return ""; },
      named: function () { return notAdded([{ card_name: spec.name, quantity: spec.qty }]); }
    });
    if (quickInput) {
      quickInput.value = "";
      quickInput.dispatchEvent(new Event("input", { bubbles: true }));
      quickInput.focus({ preventScroll: true });
    }
  }
  function showAdded(name, zone) {
    var c = rowsOf(name, zone)[0];
    if (!c) return;
    c.classList.add("justadded");
    if (c.scrollIntoView) c.scrollIntoView({ block: "nearest" });
    setTimeout(function () { c.classList.remove("justadded"); }, 2400);
  }

  var addSeq = 0;
  function badCopies() {
    toast("Copies must be a whole number from 1 to 99.", { error: true });
    quickInput.focus();
  }
  function startAdd(raw) {
    var parts = splitQty(raw);
    needName(quickInput, !parts.name);
    if (!parts.name) {
      quickInput.focus();
      if (quickInput.reportValidity) quickInput.reportValidity();
      return;
    }
    quickForm.classList.add("looking");
    var seq = ++addSeq;
    var stale = function () { return seq !== addSeq || !!(window.MtgBox && window.MtgBox.isOpen && window.MtgBox.isOpen()); };
    summaryOf(parts.name).then(function (card) {
      if (seq !== addSeq) return;
      quickForm.classList.remove("looking");
      if (stale()) return;
      if (!card && !parts.qty) { badCopies(); return; }
      if (!card) {
        var find = el("a", "btn", "Search cards");
        find.href = "/cards?q=" + enc(parts.name);
        toast("No card is named “" + parts.name + "”. Pick one from the list, or search for it.", { error: true, actions: [find] });
        return;
      }
      if (parts.number && fold(card.name).indexOf(parts.number + " ") === 0) parts.qty = 1;
      if (!parts.qty) { badCopies(); return; }
      openPreview(card.name || parts.name, parts.qty, card);
    }, function (err) {
      if (seq !== addSeq) return;
      quickForm.classList.remove("looking");
      if (stale()) return;
      if (err && !err.signedOut && !err.noConnection && (err.server || err.code === "unavailable" || err.code === "rate_limited" || err.code === "busy")) {
        if (!parts.qty) { badCopies(); return; }
        openPreview(parts.name, parts.qty, { name: parts.name });
        return;
      }
      var acts = [];
      if (err && err.signedOut) acts.push(signInAction());
      else {
        var again = el("button", "btn", "Try again");
        again.type = "button";
        again.addEventListener("click", function () { dismissToast(); startAdd(raw); });
        acts.push(again);
      }
      toast((err && err.message) || "The card could not be looked up.", { error: true, actions: acts });
    });
  }
  if (quickForm && quickInput) {
    quickForm.noValidate = true;
    quickInput.addEventListener("input", function (e) { if (e.target.value.trim()) needName(e.target, false); });
    quickInput.addEventListener("suggest:pick", function (ev) {
      var d = ev.detail || {};
      if (d.name && d.card) summaries[fold(d.name)] = d.card;
    });
    quickForm.addEventListener("submit", function (e) {
      e.preventDefault();
      startAdd(quickInput.value);
    });
  }

  function drawAddTo() {
    var old = quickForm && $(".addto", quickForm);
    if (old) old.remove();
    if (!quickForm || !addTo) return;
    var chip = el("button", "ui-chip on addto", "");
    chip.type = "button";
    chip.appendChild(el("span", "t", addTo));
    chip.appendChild(icon("x"));
    chip.setAttribute("aria-label", "Adding to " + addTo + ". Stop adding to " + addTo);
    chip.title = "Cards you add go to " + addTo + ". Press to stop.";
    chip.addEventListener("click", function () { addTo = ""; drawAddTo(); quickInput.focus(); });
    var rowEl = $(".quickrow", quickForm);
    rowEl.insertBefore(chip, rowEl.firstChild);
  }
  function addHere(name) {
    if (!quickForm) return;
    addTo = name;
    drawAddTo();
    quickForm.scrollIntoView({ block: "center" });
    quickInput.focus({ preventScroll: true });
  }

  var addWays = quickForm ? $(".addways", quickForm) : null;
  function addWaysBack() {
    if (addWays && addWays.offsetParent) return addWays;
    return $(".toolbar .toolmore") || quickInput;
  }
  function addWayItems() {
    var Menu = window.MtgMenu, items = [];
    if (!Menu) return items;
    items.push(Menu.item("Paste a list…", "copy", function () { Menu.whenClosed(function () { openBatch("paste"); }); }));
    if (quickForm && quickForm.getAttribute("data-scan") === "1") {
      items.push(Menu.item("Add from a scan…", "scan", function () { Menu.whenClosed(function () { openBatch("scan"); }); }));
    }
    items.push(Menu.item("Add a package…", "package", function () {
      Menu.whenClosed(function () {
        if (window.MtgDeckExtras) window.MtgDeckExtras.open("package", { returnFocus: addWaysBack() });
        else if (window.MtgBox) window.MtgBox.openElement("package", { returnFocus: addWaysBack() });
      });
    }));
    return items;
  }
  if (addWays && !addWays.hasAttribute("aria-disabled")) {
    if (window.MtgMenu) addWays.removeAttribute("data-box-open");
    addWays.addEventListener("click", function (e) {
      var Menu = window.MtgMenu;
      if (!Menu) return;
      e.preventDefault();
      e.stopPropagation();
      var r = addWays.getBoundingClientRect();
      Menu.open({ head: "More ways to add", label: "More ways to add", items: addWayItems(), focusBack: addWays, anchor: addWays }, r.left, r.bottom + 4);
    });
  }

  var whoEl = $("header.topbar [data-who]");
  var pasteWho = whoEl ? whoEl.getAttribute("data-who") || "" : "";
  var PASTE_KEY = "mtg-paste-" + deckId, CATS_KEY = PASTE_KEY + "-cats", SENT_KEY = PASTE_KEY + "-sent", WHO_KEY = PASTE_KEY + "-who";
  var pasteLists = [], pasteDraft = "", draftCats = { text: "", of: {} }, draftSent = false, keptCats = draftCats, pasteBox = null;
  try {
    if ((sessionStorage.getItem(WHO_KEY) || "") !== pasteWho) [PASTE_KEY, CATS_KEY, SENT_KEY, WHO_KEY].forEach(function (key) { sessionStorage.removeItem(key); });
    pasteDraft = sessionStorage.getItem(PASTE_KEY) || "";
    draftSent = !!pasteDraft.trim() && !!sessionStorage.getItem(SENT_KEY);
    var catsKept = JSON.parse(sessionStorage.getItem(CATS_KEY));
    if (catsKept && catsKept.text && catsKept.of) draftCats = catsKept;
  } catch (e) {  }
  function boardHead(line) {
    line = line.trim();
    var plain = line.length > 60 ? "" : line.replace(/[#*:\/]/g, "").split("(")[0].trim();
    var head = /^(deck|main|mainboard|maindeck|main deck|sideboard|maybeboard|considering|commanders?|companion)$/i.exec(plain);
    return !head ? null : /^side/i.test(head[1]) ? "Sideboard" : /^(maybe|consid)/i.test(head[1]) ? "Maybeboard" : "";
  }
  function closedList(text) {
    var board = text.split("\n").reduce(function (b, line) { var h = boardHead(line); return h === null ? b : h; }, "");
    return text + (!text || /\n$/.test(text) ? "" : "\n") + (board ? "Deck\n" : "");
  }
  function isHeld(list) { return !list.saving; }
  function listsText(lists) { return lists.map(function (list) { return closedList(list.text); }).join(""); }
  function catsWith(lists) {
    var of = {}, take = function (own) {
      Object.keys(own).forEach(function (line) { of[line] = (of[line] || []).concat(own[line]); });
    };
    lists.forEach(function (list) { take(list.of); });
    var own = draftCats.text && pasteDraft.indexOf(draftCats.text) === 0;
    if (own) take(draftCats.of);
    return { text: listsText(lists) + (own ? draftCats.text : ""), of: of };
  }
  function anySent(lists) { return draftSent || lists.some(function (list) { return list.sent; }); }
  function storePasted() {
    var text = listsText(pasteLists) + pasteDraft;
    try {
      if (!text.trim()) { [PASTE_KEY, CATS_KEY, SENT_KEY, WHO_KEY].forEach(function (key) { sessionStorage.removeItem(key); }); return; }
      sessionStorage.setItem(WHO_KEY, pasteWho);
      sessionStorage.setItem(PASTE_KEY, text);
      sessionStorage.setItem(CATS_KEY, JSON.stringify(catsWith(pasteLists)));
      if (anySent(pasteLists)) sessionStorage.setItem(SENT_KEY, "1"); else sessionStorage.removeItem(SENT_KEY);
    } catch (e) {  }
  }
  function pastedText() {
    var held = pasteLists.filter(isHeld);
    keptCats = catsWith(held);
    return listsText(held) + pasteDraft;
  }
  function takePasted(text) {
    var held = pasteLists.filter(isHeld);
    draftSent = !!text.trim() && anySent(held);
    draftCats = keptCats;
    pasteDraft = text;
    pasteLists = pasteLists.filter(function (list) { return list.saving; });
    storePasted();
  }
  function startPasted(text, changes, rest) {
    takePasted(text);
    var list = { text: text, of: linesFor(changes).of, sent: false, saving: true };
    pasteLists.push(list);
    pasteDraft = rest;
    draftSent = false;
    draftCats = { text: "", of: {} };
    storePasted();
    return list;
  }
  function setPasted(list, now) {
    if (pasteLists.indexOf(list) < 0) {
      if (now.saving && pasteDraft.trim()) { draftSent = true; storePasted(); }
      return;
    }
    if (now.done) pasteLists.splice(pasteLists.indexOf(list), 1);
    if (now.left) Object.assign(list, linesFor(now.left));
    if (now.sent !== undefined) list.sent = now.sent;
    list.saving = !!now.saving;
    storePasted();
    if (pasteBox && pasteBox.area.isConnected) pasteBox.draw();
  }
  function catsOfLines(changes) {
    var of = {};
    changes.forEach(function (ch) { (of[lineKey(ch)] = of[lineKey(ch)] || []).push({ cat: ch.category || "", n: ch.quantity || 1 }); });
    return of;
  }
  function lineKey(ch) { return lineOf(ch) + (ch.board ? "\n" + ch.board : ""); }
  function linesFor(changes) {
    var lines = [], boards = { Sideboard: [], Maybeboard: [] };
    var of = catsOfLines(changes.filter(function (ch) { return !boards[ch.category]; }));
    changes.forEach(function (ch) { (boards[ch.category] || lines).push((ch.quantity || 1) + " " + lineOf(ch)); });
    Object.keys(boards).forEach(function (b) { if (boards[b].length) lines = lines.concat(b, boards[b]); });
    return { text: lines.join("\n") + "\n", of: of };
  }
  function sentBefore(area) {
    if (!area || !area.value.trim() || !anySent(pasteLists.filter(isHeld))) return "";
    return "These lines were sent to the deck before, so some may be in it already. Check the deck before you add them again.";
  }
  function keptParts(ch, text) {
    var kept = [].concat(keptCats.text && text.indexOf(keptCats.text) === 0 && keptCats.of[lineKey(ch)] || []);
    var each = Object.create(null), sum = 0;
    kept.forEach(function (k) {
      var cat = typeof k === "string" ? k : k.cat;
      each[cat] = (each[cat] || 0) + (k.n || 0);
      sum += k.n || 0;
    });
    var cats = Object.keys(each);
    if (cats.length === 1) return [{ cat: cats[0], n: ch.quantity || 1 }];
    return cats.length && sum === (ch.quantity || 1) ? cats.map(function (cat) { return { cat: cat, n: each[cat] }; }) : [];
  }
  function finishSaid(ch) {
    var finish = String(ch.finish || (ch.foil === true ? "foil" : "")).toLowerCase();
    return finish === "foil" || finish === "etched" ? " " + finishWord(finish) : "";
  }
  function lineOf(ch) {
    var finish = finishSaid(ch).trim().toLowerCase();
    return ch.card_name + (ch.set_code ? " (" + String(ch.set_code).toUpperCase() + ")" + (ch.collector_number ? " " + ch.collector_number : "") : "") +
      (finish === "foil" ? " *F*" : finish === "etched" ? " *E*" : "");
  }
  var MAX_PASTE_LINES = 250, MAX_PASTE_LINE = 300;
  function openBatch(kind, scanId) {
    var Box = window.MtgBox;
    if (!Box) return;
    var body = el("div", "batch");
    var picker = null, area = null;
    if (kind === "paste") {
      area = el("textarea", "cardlines");
      area.id = "batch-text";
      area.rows = 6;
      area.maxLength = 20000;
      area.placeholder = "2 Lightning Bolt\n1 Sol Ring";
      area.value = pastedText();
      area.addEventListener("input", function () { takePasted(area.value); });
      body.appendChild(boxField("One card per line, with a count in front (“2\u00a0Lightning Bolt”)", area));
    } else {
      var slab = el("label", null, "Scan");
      slab.htmlFor = "batch-scan";
      picker = el("select");
      picker.id = "batch-scan";
      var wait = el("option", null, "Loading your scans…");
      wait.value = "";
      picker.appendChild(wait);
      var sw = el("span", "sel");
      sw.appendChild(picker);
      var srow = el("div", "field");
      srow.appendChild(slab);
      srow.appendChild(sw);
      body.appendChild(srow);
    }
    var review = el("div", "batchreview");
    body.appendChild(review);
    var backup = null;
    if (quickForm && quickForm.getAttribute("data-backups") === "1") {
      var bl = el("label", "check batchbackup");
      backup = el("input");
      backup.type = "checkbox";
      backup.checked = quickForm.getAttribute("data-backup-default") === "1";
      bl.appendChild(backup);
      bl.appendChild(document.createTextNode(" Also keep a backup copy on Archidekt"));
      body.appendChild(bl);
    }
    var found = [], toldAll = function () { found.forEach(function (f) { f.told(); }); };
    var checkSeq = 0, skippedNote = "", sentShown = "", usedText = "", leftText = "";
    var check = Box.button(kind === "paste" ? "Check the list" : "Show the cards", "primary", null, {});
    var add = Box.button("Add", "primary", null, { icon: "plus" });
    add.hidden = true;
    var box = Box.open({
      title: kind === "paste" ? "Paste a list" : "Add from a scan", wide: true, body: body, returnFocus: addWaysBack(),
      actions: [Box.button("Cancel", "btn", null, { cancel: true }), check, add]
    });
    box.panel.classList.add("batchbox");
    function showReview(d) {
      review.textContent = "";
      found = [];
      var changes = (d && d.changes) || [];
      if (area) changes = changes.reduce(function (all, ch) {
        var kept = keptParts(ch, area.value);
        return all.concat(kept.length ? kept.map(function (k) { return Object.assign({}, ch, { quantity: k.n, kept: k.cat }); }) : ch);
      }, []);
      var items = (d && (d.cards || d.items)) || [];
      var types = Object.create(null);
      items.forEach(function (it) { if (it && it.card && it.card.name) types[fold(it.card.name)] = it.card.type_line || ""; });
      var missed = items.filter(function (it) { return it && (!it.card || it.status === "conflict" || it.status === "deferred"); });
      if (!changes.length && !missed.length) {
        review.appendChild(el("p", "muted", kind === "paste" ? "Nothing to add: paste one card per line." : "This scan has no cards."));
        add.hidden = true; check.hidden = kind !== "paste";
        return;
      }
      var all = categorySelect("batch-all", "", "");
      all.options[0].text = "Each card's own category";
      var aw = el("span", "sel");
      aw.appendChild(all);
      var allRow = el("div", "field batchall");
      allRow.style.marginTop = ".75rem";
      var al = el("label", null, "Put them in");
      al.htmlFor = "batch-all";
      allRow.appendChild(al);
      allRow.appendChild(aw);
      if (changes.length) review.appendChild(allRow);
      var noted = Object.create(null);
      items.forEach(function (it) {
        if (it && it.card && it.note && (it.printing_not_found || it.finish_unavailable || it.status === "fuzzy")) (noted[fold(it.card.name)] = noted[fold(it.card.name)] || []).push(it.note);
      });
      var ul = el("ul", "ui-lines batchlist");
      changes.forEach(function (ch, i) {
        var tc = typeCategory(types[fold(ch.card_name)]);
        var li = el("li");
        li.appendChild(el("span", "q", String(ch.quantity || 1)));
        var nm = el("span", "nm", ch.card_name);
        var made = (ch.set_code ? " " + String(ch.set_code).toUpperCase() + " #" + ch.collector_number : "") + finishSaid(ch);
        if (made) nm.appendChild(el("small", "muted", made));
        (noted[fold(ch.card_name)] || []).forEach(function (why) { nm.appendChild(el("small", "muted", " " + why.charAt(0).toUpperCase() + why.slice(1) + ".")); });
        delete noted[fold(ch.card_name)];
        li.appendChild(nm);
        var filed = ch.kept !== undefined ? ch.kept : ch.board || "";
        var sel = categorySelect("batch-cat-" + i, tc, addTo);
        if (ch.kept === "") sel.value = "";
        if (filed) {
          if (!Array.prototype.some.call(sel.options, function (o) { return o.value === filed; })) {
            var fo = el("option", null, isSide(filed) ? filed + " (not in the deck)" : filed);
            fo.value = filed;
            sel.insertBefore(fo, sel.lastElementChild);
          }
          sel.value = filed;
        }
        sel.setAttribute("aria-label", "Category of " + ch.card_name);
        var held = el("small", "muted inDeck", ""), told = function () { held.textContent = heldText(ch, sel, found); };
        nm.appendChild(held);
        sel.addEventListener("change", toldAll);
        watchNewCategory(sel, toldAll);
        var w = el("span", "sel");
        w.appendChild(sel);
        li.appendChild(w);
        ul.appendChild(li);
        found.push({ change: ch, select: sel, told: told });
      });
      toldAll();
      missed.forEach(function (it) {
        var li = el("li", "miss");
        var nameIn = (it.input && it.input.name) || "";
        var rawIn = (it.input && it.input.raw) || "";
        li.appendChild(el("span", "q", String(it.quantity || 1)));
        var why = !it.card ? ": no card has this name" : it.status === "deferred" ? ": not looked up in time, check the list again" : ": its set and name disagree, so it is left out";
        li.appendChild(el("span", "nm", (nameIn || (it.card && it.card.name) || (it.card ? "A line" : "A line without a readable name")) + (it.card || nameIn ? why : "")));
        var sug = !it.card ? (it.suggestions || [])[0] : "";
        if (sug && area) {
          var fix = el("button", "btn", "Use " + sug);
          fix.type = "button";
          fix.addEventListener("click", function () {
            var done = false;
            area.value = area.value.split(/\r?\n/).map(function (line) {
              if (done) return line;
              if (rawIn && line.trim() === rawIn.trim()) {
                done = true;
                var m = /^(\s*\d{1,3}\s*[xX×]?\s+)/.exec(line);
                return (m ? m[1] : "") + sug;
              }
              if (nameIn && line.indexOf(nameIn) >= 0) { done = true; return line.replace(nameIn, sug); }
              return line;
            }).join("\n");
            area.dispatchEvent(new Event("input", { bubbles: true }));
            check.click();
          });
          li.appendChild(fix);
        }
        ul.appendChild(li);
      });
      review.appendChild(ul);
      all.addEventListener("change", function () {
        if (all.value === NEW_CAT) return;
        found.forEach(function (f) { f.select.value = all.value; if (window.MtgSelect) window.MtgSelect.refresh(f.select); });
        toldAll();
      });
      watchNewCategory(all, function (v) {
        found.forEach(function (f) {
          if (v && !Array.prototype.some.call(f.select.options, function (o) { return o.value === v; })) {
            var o = el("option", null, v); o.value = v; f.select.insertBefore(o, f.select.lastElementChild);
          }
          f.select.value = v;
          if (window.MtgSelect) window.MtgSelect.refresh(f.select);
        });
        toldAll();
      });
      body.classList.add("checked");
      if (area) { area.className = "cardlines short"; area.rows = 2; area.style.height = ""; area.style.minHeight = "0"; }
      var copies = changes.reduce(function (t, ch) { return t + (ch.quantity || 1); }, 0);
      review.appendChild(el("p", "muted small batchsum", copies + (copies === 1 ? " card" : " cards") + " ready" + (missed.length ? " · " + missed.length + (missed.length === 1 ? " line matches" : " lines match") + " no card and will be left out" : "") + "."));
      add.textContent = "";
      add.appendChild(icon("plus"));
      add.appendChild(document.createTextNode(" Add " + copies + (copies === 1 ? " card" : " cards")));
      add.hidden = !changes.length;
      if (backup) backup.parentNode.hidden = !changes.length;
      check.hidden = kind !== "paste" || !!changes.length;
    }
    function lookUp() {
      box.note("");
      if (kind === "paste") {
        var lines = [], tooLong = 0, over = 0, board = "", boards = [], used = [], stays = [], under = "";
        area.value.split(/\r?\n/).forEach(function (line) {
          line = line.trim();
          var head = boardHead(line);
          if (head !== null) board = head;
          var long = line.length > MAX_PASTE_LINE, past = !long && lines.length >= MAX_PASTE_LINES;
          if (!line || head !== null || line.charAt(0) === "#" || line.indexOf("//") === 0) { used.push(line); return; }
          if (long || past) { if (board !== under) stays.push(board || "Deck"); under = board; stays.push(line); } else used.push(line);
          if (long) tooLong += 1;
          else if (past) over += 1;
          else { lines.push(line); boards.push(/^SB:/i.test(line) ? "Sideboard" : board); }
        });
        if (!lines.length) { box.fieldError(area, tooLong ? "No line reads as a card: each is longer than a card line can be." : "Paste one card per line first."); return; }
        var left = [];
        if (over) left.push(over + (over === 1 ? " line" : " lines") + " past the first " + MAX_PASTE_LINES);
        if (tooLong) left.push(tooLong + (tooLong === 1 ? " line" : " lines") + " too long to be a card line");
        skippedNote = left.length ? "Left out: " + left.join("; ") + (over + tooLong === 1 ? ". It stays" : ". They stay") + " in this box for a second paste." : "";
        usedText = used.join("\n");
        leftText = stays.join("\n");
        var seq = ++checkSeq;
        box.busy(true);
        Promise.all(["", "Sideboard", "Maybeboard"].map(function (b) {
          var mine = lines.filter(function (l, i) { return boards[i] === b; });
          if (!mine.length) return null;
          return window.MtgFetch.json("/scan/api/resolve", {
            method: "POST", csrf: CSRF, body: JSON.stringify({ cards: mine }), reads: true, what: "nothing was added"
          }).then(function (d) {
            if (b && d && d.changes) d.changes.forEach(function (ch) { ch.board = b; });
            return d;
          });
        })).then(function (all) {
          all = all.filter(Boolean);
          return all.filter(function (d) { return d.ok === false; })[0] || {
            changes: [].concat.apply([], all.map(function (d) { return d.changes || []; })), cards: [].concat.apply([], all.map(function (d) { return d.cards || []; }))
          };
        }).then(function (d) {
          if (seq !== checkSeq) return;
          box.busy(false);
          if (d && d.ok === false) { box.note(d.message || "The list could not be checked. Nothing was added.", true); return; }
          showReview(d);
          sentShown = sentBefore(area);
          var told = [skippedNote, sentShown].filter(Boolean).join(" ");
          if (told) box.note(told, true);
        }, function (err) {
          if (seq !== checkSeq) return;
          box.busy(false);
          box.note(err && err.message ? err.message : "The list could not be checked: no connection. Nothing was added.", true);
        });
      } else {
        if (!picker.value) return;
        var sseq = ++checkSeq;
        box.busy(true);
        window.MtgFetch.json("/scan/api/sessions/" + enc(picker.value), { method: "GET", what: "the scan could not be read" })
          .then(function (d) {
            if (sseq !== checkSeq) return;
            box.busy(false);
            if (d && d.ok === false) { box.note(d.message || "The scan could not be read.", true); return; }
            showReview(d);
          }, function (err) {
            if (sseq !== checkSeq) return;
            box.busy(false);
            box.note(err && err.message ? err.message : "The scan could not be read: no connection.", true);
          });
      }
    }
    check.addEventListener("click", lookUp);
    var recheck = function () {
      body.classList.remove("checked");
      area.className = "cardlines";
      area.rows = 6;
      area.style.minHeight = "";
      checkSeq += 1;
      box.busy(false);
      if (found.length) { review.textContent = ""; found = []; add.hidden = true; check.hidden = false; }
    };
    if (area) {
      area.addEventListener("input", recheck);
      pasteBox = { area: area, draw: function () {
        var checked = found.length > 0;
        if (checked) draftCats = { text: pasteDraft, of: catsOfLines(found.map(function (f) { return Object.assign({}, f.change, { category: catValue(f.select) || "" }); })) };
        var text = pastedText(), more = text.length - area.value.length, from = area.selectionStart, to = area.selectionEnd;
        if (text === area.value) return;
        area.value = text;
        if (document.activeElement === area) area.setSelectionRange(Math.max(0, from + more), Math.max(0, to + more));
        recheck();
        if (checked) lookUp();
      } };
    }
    var sent = false;
    add.addEventListener("click", function () {
      if (sent || !found.length) return;
      var open = found.filter(function (f) { return catValue(f.select) === null; })[0];
      if (open) {
        askNewName(box, open.select);
        return;
      }
      var split = found.filter(function (f) {
        var cat = catValue(f.select) || "", rows = heldRows(f.change, cat);
        return cat && found.some(function (o) {
          var other = catValue(o.select) || "";
          return o !== f && other && other !== cat && heldRows(o.change, other).some(function (c) { return rows.indexOf(c) >= 0; });
        });
      })[0];
      if (split) {
        box.note(split.change.card_name + " is in the deck already, and its copies share one category. Pick the same category on each of its lines.", true);
        split.select.focus();
        return;
      }
      var before = sentBefore(area);
      if (before && before !== sentShown) {
        sentShown = before;
        box.note([skippedNote, before].filter(Boolean).join(" "), true);
        return;
      }
      sent = true;
      var changes = found.map(function (f) {
        var ch = {};
        Object.keys(f.change).forEach(function (k) { if (k !== "board" && k !== "kept") ch[k] = f.change[k]; });
        var c = catValue(f.select) || "";
        if (c) ch.category = c; else delete ch.category;
        if (isSide(c)) ch.zone = "side"; else delete ch.zone;
        return ch;
      });
      var withBackup = !!(backup && backup.checked);
      box.close();
      var list = area ? startPasted(usedText, changes, leftText) : null;
      addMany(changes, withBackup, list ? function (now) { setPasted(list, now); } : null);
    });
    if (kind === "scan") {
      window.MtgFetch.json("/scan/api/sessions", { method: "GET", what: "your scans could not be listed" }).then(function (d) {
        picker.textContent = "";
        var list = (d && d.sessions) || [];
        if (!list.length) {
          var none = el("option", null, "No saved scans yet");
          none.value = "";
          picker.appendChild(none);
          review.textContent = "";
          var go = el("a", "btn", "Open Scan");
          go.href = "/scan";
          var p = el("p", "muted", "Scan a pile of cards on the Scan page, then add them here. ");
          p.appendChild(go);
          review.appendChild(p);
          check.hidden = true;
        } else {
          list.forEach(function (sess) {
            var o = el("option", null, sess.name + (sess.card_count ? " (" + sess.card_count + ")" : ""));
            o.value = sess.id;
            picker.appendChild(o);
          });
          if (scanId && list.some(function (sess) { return sess.id === scanId; })) picker.value = scanId;
          check.hidden = true;
          lookUp();
        }
        if (window.MtgSelect) window.MtgSelect.refresh(picker);
      }, function (err) { box.note(err && err.message ? err.message : "Your scans could not be listed: no connection.", true); });
      picker.addEventListener("change", lookUp);
    } else if (area.value.trim()) {
      lookUp();
    }
  }
  function heldRows(ch, cat) { return savedRows(ch.card_name, isSide(cat) ? "side" : "main").filter(function (c) { return growsRow(c, ch); }); }
  function placeOf(card) { return savedOf(card).cats[0] || (byCategory && stackOf(card)) || ""; }
  function heldText(ch, sel, found) {
    var cat = catValue(sel) || "", rows = heldRows(ch, cat);
    if (!cat && rows.length) found.forEach(function (o) {
      var other = catValue(o.select) || "";
      if (!cat && other && heldRows(o.change, other).some(function (c) { return rows.indexOf(c) >= 0 && placeOf(c) !== other; })) cat = other;
    });
    if (!rows.length || (cat && rows.every(function (c) { return placeOf(c) === cat; }))) return "";
    var from = rows.map(function (c) { return placeOf(c) || "no category"; }).filter(function (n, i, all) { return all.indexOf(n) === i; }).join(" and ");
    return " Already in the deck (" + from + "). " + (!cat ? "The copies join it there." : rows.length > 1 ? "The copies join one of its rows, and that row moves to " + cat + "." : "All its copies move to " + cat + ".");
  }
  function fileAdded(part, d, asked) {
    var changes = [], inverse = [], unsure = !d || !d.rows;
    var picked = part.filter(function (ch) { return ch.category; });
    if (!picked.length) return;
    if (!unsure) picked.forEach(function (ch) {
      sameFace(d.rows, ch.card_name).forEach(function (r) {
        var is = { set: String(r.set_code || "") + " " + (r.collector_number || ""), finish: finishWord(r.finish || "Normal") }, cats = r.categories || [];
        if (r.zone !== (ch.zone || "main") || !r.relation_id || !growsAs(is, ch)) return;
        if (picked.some(function (o) { return o.category === (cats[0] || r.stack) && frontFace(o.card_name) === frontFace(r.name) && growsAs(is, o); })) return;
        if (!d.grown && sameFace(d.rows, ch.card_name).filter(function (o) { return o.zone === r.zone; }).length > 1) { unsure = true; return; }
        if (d.grown && !d.grown.some(function (g) { return g.relation_id === r.relation_id; })) return;
        if (changes.some(function (o) { return o.relation_id === r.relation_id; })) return;
        var one = { action: "set_category", card_name: r.name, relation_id: r.relation_id }, back = Object.assign({}, one);
        if (r.zone === "side") { one.zone = "side"; back.zone = "side"; }
        one.category = ch.category;
        if (cats.length) back.category = cats[0]; else back.back = true;
        if (cats.length > 1) back.categories = cats;
        changes.push(one);
        inverse.push(back);
      });
    });
    if (unsure) toast("The cards are added. One that was in the deck already may still be in its old category: reload the page to check.", { warn: true, sticky: true, actions: [reloadAction()] });
    if (!changes.length) return;
    tick++;
    changes.forEach(function (ch) { touches.push({ change: ch, what: "Move", at: tick, list: true }); });
    var named = renames.length, warnings = (d.already && d.already.length ? [alreadyText(d)] : []).concat(d.warnings || [], d.ended ? d.ended.trim() : []);
    var adds = past[past.length - 1], whose = "", to = "", sent = null;
    if (adds && adds.changes !== part) adds = null;
    var together = function () { return !!adds && past[past.length - 1] === adds; };
    var noteNow = function () { return (together() ? "Added, and moved " + whose + to + "." : "The cards are added, and " + whose + (sent.length === 1 ? " is" : " are") + " moved" + to + ". Undo takes back only the move.") + " Snapshot kept under History."; };
    var oneStep = function () {
      var move = past[past.length - 1], n = past.length;
      if (!adds || !move || move.changes !== sent || past[n - 2] !== adds) return;
      adds.filed = { changes: move.changes, inverse: move.inverse };
      past.pop();
      syncHist();
    };
    background({
      card: null, what: "Move", asked: tick,
      start: function () {
        catsNow(changes, named);
        catsNow(inverse, named);
        named = renames.length;
        var keep = changes.map(function (ch) {
          return !touches.some(function (t) { return (t.what === "Move" || t.what === "Removal") && !t.list && t.at > asked && sameCard(ch, t.change); });
        });
        var now = changes.filter(function (ch, i) { return keep[i]; });
        if (!now.length) return null;
        var dest = now.map(function (ch) { return ch.category; }).filter(function (n, i, all) { return all.indexOf(n) === i; });
        sent = now;
        whose = now.length === 1 ? now[0].card_name : now.length + " cards that were in the deck already";
        to = " to " + (dest.length === 1 ? dest[0] : "the categories you picked");
        return {
          changes: now, asOf: named, inverse: inverse.filter(function (ch, i) { return keep[i]; }),
          warnings: warnings, saying: "Moving " + whose + to + "…", note: noteNow()
        };
      },
      note: noteNow,
      saved: oneStep,
      retried: oneStep,
      undo: function () { return ""; },
      named: function () {
        return [changes.length === 1 ? changes[0].card_name + " is added, and still in " + (inverse[0].category || "no category") + "." : "The cards are added, and " + changes.length + " of them are still in their old category."].concat(warnings).join(" ");
      }
    });
  }
  function takenOut(ch, asked) {
    var zone = ch.zone === "side" ? "side" : "main", at = 0;
    touches.forEach(function (t) {
      if (t.what === "Removal" && t.at > asked && (t.change.zone === "side" ? "side" : "main") === zone && sameCard(ch, t.change)) at = t.at;
    });
    return at > 0 && (!seenNow(ch) ||
      touches.some(function (t) { return t.what === "Add" && !t.list && t.at > at && sameCard(ch, t.change); }));
  }
  function addMany(changes, withBackup, keep) {
    var PART = 40;
    var split = changes.length <= PART ? [] : changes.filter(function (ch) {
      return changes.some(function (o) { return (o.category || "") !== (ch.category || "") && frontFace(o.card_name) === frontFace(ch.card_name); });
    });
    if (split.length) {
      split.sort(function (a, b) { return frontFace(a.card_name) < frontFace(b.card_name) ? -1 : frontFace(a.card_name) > frontFace(b.card_name) ? 1 : 0; });
      changes = split.concat(changes.filter(function (ch) { return split.indexOf(ch) < 0; }));
    }
    noteTouch(changes);
    var asked = ++tick, named = renames.length, older = "";
    var renamed = function () { catsNow(changes, named); named = renames.length; };
    var send = function (i) {
      var part = changes.slice(i, i + PART), rest = changes.slice(i + PART), stayed = "";
      var unsure = function () {
        if (!keep) return "";
        renamed();
        keep({ left: part.concat(rest), sent: true });
        return "Paste a list still holds what may be missing; check the deck before you add it again.";
      };
      var stopped = function () {
        var left = part.concat(rest);
        renamed();
        if (keep) keep({ left: left, sent: false });
        var n = left.reduce(function (t, ch) { return t + (ch.quantity || 1); }, 0);
        return i === 0 && !rest.length ? "" : (n === 1 ? "1 card of the list wasn't added" : n + " cards of the list weren't added") + (keep ? "; Paste a list holds them." : ".");
      };
      var next = function (d) {
        if (d && d.applied === false) { if (keep) keep(rest.length ? { left: rest, sent: false } : { sent: true }); return; }
        if (d && d.ended) older = d.ended;
        fileAdded(part, d, asked);
        if (rest.length) { if (keep) keep({ left: rest, sent: false, saving: true }); send(i + PART); }
        else if (keep) keep({ done: true });
      };
      background({
        card: null, what: "Add", adds: part, rest: rest, asked: asked,
        held: keep ? " Paste a list still holds what may be missing; check the deck before you add it again." : "",
        start: function () {
          renamed();
          var inverse = [], seen = {}, keys = 0, sure = true;
          var out = [];
          if (i && !this.begun) {
            part = part.filter(function (ch) { var gone = takenOut(ch, asked); if (gone) out.push(ch); return !gone; });
            this.adds = part;
            var kept = out.length ? namesOf(out).map(function (n) { return out.filter(function (ch) { return frontFace(ch.card_name) === n; })[0].card_name; }).join(", ") + (namesOf(out).length === 1 ? " was" : " were") + " taken out of the deck meanwhile, so the list's other copies weren't added." : "";
            if (!part.length) { toast(kept, { warn: true, sticky: true }); next(null); return null; }
            tick++;
            part.forEach(function (ch) { touches.push({ change: ch, what: "Add", at: tick, list: true }); });
            this.marks.push(tick);
            stayed = kept ? " " + kept : "";
          }
          this.begun = true;
          if (keep) keep({ sent: true, saving: true });
          part.forEach(function (ch) {
            var zone = ch.zone === "side" ? "side" : "main";
            var key = zone + "\u0000" + frontFace(ch.card_name);
            var had = savedRows(ch.card_name, zone);
            if (had.length && !had.some(function (c) { return growsRow(c, ch); })) sure = false;
            if (seen[key]) return;
            seen[key] = 1;
            keys++;
            var inv = undoAdd(ch, had);
            if (inv) inverse.push(inv); else sure = false;
          });
          if (serverFiltered) sure = false;
          if (!sure || inverse.length !== keys) inverse = [];
          var copies = part.reduce(function (t, ch) { return t + (ch.quantity || 1); }, 0);
          return {
            changes: part, asOf: named, inverse: inverse, backup: withBackup && i === 0,
            saying: "Adding " + copies + (copies === 1 ? " card…" : " cards…"),
            note: "Added " + copies + (copies === 1 ? " card" : " cards") + "." + stayed + " Snapshot kept under History." + older
          };
        },
        saved: next,
        retried: function (d, at) { asked = at; next(d); },
        undo: stopped,
        named: function () { return notAdded(part.concat(rest)); },
        unsure: unsure,
        waits: function () { if (keep) keep({ saving: true }); },
        still: function () { if (keep) keep({ sent: !!this.unclear }); }
      });
    };
    send(0);
  }
  (function () {
    if (!quickForm || !window.URLSearchParams) return;
    var q = new URLSearchParams(location.search);
    var name = (q.get("add") || "").trim(), scan = (q.get("scan_session") || "").trim();
    if (!name && !scan) return;
    q.delete("add"); q.delete("scan_session");
    try { history.replaceState(history.state, "", location.pathname + (q.toString() ? "?" + q.toString() : "") + location.hash); } catch (e) {  }
    var go = function () {
      if (name) { quickInput.value = name.slice(0, 200); startAdd(quickInput.value); }
      else if (quickForm.getAttribute("data-scan") === "1") openBatch("scan", scan);
    };
    if (document.readyState === "complete") setTimeout(go, 0); else window.addEventListener("load", go);
  })();

  function addedSince(ch, names, said) {
    var err = new Error(said ? said + "." : ch.card_name + " was changed after the add was sent; nothing was added.");
    err.gone = true;
    err.whole = !!said;
    saving = true;
    return readRows(names).then(function (d) { err.answer = d; }, function () {  }).then(function () { saving = false; throw err; });
  }
  function sendAgain(plan, job) {
    noteTouch(plan.changes.concat(job.rest || []), job.what);
    job.asked = tick;
    job.marks = [tick];
    bgCount++;
    bgCards.push(job.card);
    syncHist();
    if (job.adds || job.by > 0) addJobs.push(job);
    if (job.waits) job.waits();
    var done = function () { bgCount--; addsEnd(job); dropMissing(job.card); syncHist(); };
    bgQueue = bgQueue.then(idle).then(function () {
      bgCards.splice(bgCards.indexOf(job.card), 1);
      if (job.what === "Add") plan.inverse = job.start().inverse;
      if (job.note) plan.note = job.note();
      planNow(plan, job);
      if (job.by && job.doubt && job.first && countBase(plan.changes[0]) !== job.first[0])
        return addedSince(plan.changes[0], namesOf(plan.changes), "Change to " + plan.changes[0].card_name + " not sent again: its count has changed since").catch(function (err) { notSaved(plan, job, err, true); });
      aim(plan, job);
      inverseNow(plan, job);
      if (plan.short) return notSent(plan, job, true);
      if (!job.may) plan.changes.forEach(function (ch) { if (ch.action === "add") delete ch.seen; });
      else if (job.first) {
        var other = plan.changes.filter(function (ch, i) { return ch.action === "add" && countBase(ch) !== job.first[i]; })[0];
        if (other) return addedSince(other, namesOf(plan.changes)).catch(function (err) { notSaved(plan, job, err, true); });
        plan.changes.forEach(function (ch) { if (ch.action === "add") ch.seen = seenNow(ch); });
      }
      savingNote(plan.saying, true, job.card, job.what);
      return saveEdit(plan.changes, plan.inverse, { note: plan.note, warnings: plan.warnings, backup: plan.backup, asked: job.asked, told: plan.told }).then(function (d) { if (job.retried) job.retried(d, job.asked); }, function (err) { notSaved(plan, job, err, true); });
    }).then(done, function () { if (job.still) job.still(); done(); });
  }
  var SPOT_ATTRS = ["data-cat", "data-allcats", "data-zone"];
  function spotOf(card) {
    var st = card.closest(".stack");
    return {
      list: card.parentNode, next: card.nextSibling, stack: st, stackNext: st && st.nextSibling,
      attrs: SPOT_ATTRS.map(function (a) { return card.getAttribute(a); }), side: card.classList.contains("side")
    };
  }
  function spotIn(spot, cat, cats, zone, card) {
    if (cat === spot.attrs[0]) return spot;
    var st = byCategory ? ensureStack(cat) || stackByName(cat) : null;
    return Object.assign({}, spot, st ? { list: $(".cards, .rows", st), next: null, stack: st, stackNext: st.nextSibling } : {}, {
      attrs: [cat, cats && cats.length > 1 ? JSON.stringify(cats) : null, zone],
      side: zone === "side" && card.classList.contains("row")
    });
  }
  function putBack(card, spot, fileOnly) {
    if (fileOnly) {
      SPOT_ATTRS.forEach(function (a, i) { if (spot.attrs[i] === null) card.removeAttribute(a); else card.setAttribute(a, spot.attrs[i]); });
      card.classList.toggle("side", spot.side);
      return;
    }
    var st = spot.stack, list = spot.list;
    if (st && !st.isConnected) {
      var same = stackByName(st.getAttribute("data-group"));
      if (same) st = same;
      else cards.insertBefore(st, spot.stackNext && spot.stackNext.parentNode === cards ? spot.stackNext : null);
    }
    if (st) list = $(".cards, .rows", st);
    var focused = document.activeElement === card;
    if (list) list.insertBefore(card, spot.next && spot.next.parentNode === list ? spot.next : null);
    if (focused) card.focus();
    SPOT_ATTRS.forEach(function (a, i) { if (spot.attrs[i] === null) card.removeAttribute(a); else card.setAttribute(a, spot.attrs[i]); });
    card.classList.toggle("side", spot.side);
    refreshStacks();
  }
  function focusNear(stack) {
    var next = (stack && stack.isConnected && $(".c, .row", stack)) || $(".c, .row", cards);
    if (next) next.focus();
  }

  var removedCards = {}, leaving = [], missing = [];
  function dropMissing(card) {
    if (missing.indexOf(card) < 0 || waits(card)) return;
    missing = missing.filter(function (c) { return c !== card; });
    if (!card.isConnected) return;
    keepRemoved(card, stackOf(card));
    card.remove();
    refreshStacks();
    if (menu && !menuCard.isConnected) closeMenu();
  }
  function keepRemoved(card, home) {
    var face = frontFace(card.getAttribute("data-card"));
    (removedCards[face] = removedCards[face] || []).push({ card: card, home: home });
  }
  function stackByName(name) {
    return $$(".stack", cards).filter(function (st) { return st.getAttribute("data-group") === name; })[0] || null;
  }
  function makeStack(name) {
    var st = el("section", "stack");
    st.setAttribute("data-group", name);
    var head = el("div", "stackhead");
    var h2 = el("h2");
    var out = excluded.indexOf(name) >= 0;
    var title = el("span", out ? "title out" : "title", name);
    title.title = name;
    h2.appendChild(title);
    head.appendChild(h2);
    head.appendChild(el("div", "meta", "0 cards"));
    if (out) head.appendChild(el("span", "ui-tag outtag", "Not in deck"));
    st.appendChild(head);
    var rows = cards.classList.contains("text") || cards.classList.contains("table") || cards.classList.contains("brewer");
    var list = rows ? el("ul", "plain rows") : el("div", "cards");
    var th = $(".rows > .th", cards);
    if (th) list.appendChild(th.cloneNode(true));
    st.appendChild(list);
    return st;
  }
  function ensureStack(name, any) {
    var st = stackByName(name);
    if (st || (!byCategory && !any)) return st;
    st = makeStack(name);
    var side = byCategory ? excluded.map(stackByName).filter(Boolean)[0] : $$(".stack", cards).filter(function (x) {
      var first = $(".c, .row", x);
      return first && zoneOf(first) === "side";
    })[0];
    var addcat = $(".addcat", cards), empty = $(".deck-empty", cards);
    if (empty) empty.remove();
    if (side && excluded.indexOf(name) < 0) cards.insertBefore(st, side);
    else if (addcat && addcat.parentNode === cards) cards.insertBefore(st, addcat);
    else cards.appendChild(st);
    return st;
  }
  function newCard(r) {
    if (!r.html) return null;
    var t = document.createElement("template");
    t.innerHTML = r.html;
    var card = t.content.firstElementChild;
    if (!card) return null;
    if (canDrag) card.setAttribute("draggable", "true");
    return card;
  }
  var qtyLabels = [];
  function setQty(card, qty) {
    card.setAttribute("data-qty", String(qty));
    var q = $(".qty, .q", card);
    if (q) q.textContent = String(qty);
    if (q && q.matches(".qty")) q.hidden = qty < 2;
    qtyLabels = qtyLabels.filter(function (l) {
      if (!l.el.isConnected) return false;
      if (l.card === card) l.show();
      return true;
    });
  }
  function setFinish(card, finish) {
    card.setAttribute("data-finish", finish);
    var badge = $(".finish", card);
    if (finish === "Normal") { if (badge) badge.remove(); return; }
    if (!badge) {
      var name = $(".name", card);
      if (!name) return;
      badge = el("span", "finish");
      name.parentNode.insertBefore(badge, name.nextSibling);
    }
    badge.title = finish;
    badge.setAttribute("role", "img");
    badge.setAttribute("aria-label", finish);
    badge.textContent = "";
    var letter = el("span", null, finish.charAt(0));
    letter.setAttribute("aria-hidden", "true");
    badge.appendChild(letter);
  }
  function splitLabel(label) {
    var i = (label || "").lastIndexOf(",");
    var name = (i < 0 ? label || "" : label.slice(0, i)).trim();
    var colour = i < 0 ? "" : label.slice(i + 1).trim();
    if (/^#[0-9a-fA-F]{3}$/.test(colour)) colour = "#" + colour.slice(1).replace(/./g, function (c) { return c + c; });
    return { name: name, colour: /^#[0-9a-fA-F]{6}$/.test(colour) ? colour.toLowerCase() : "" };
  }
  function tagColour(tag) { return tag.colour || (tag.name ? "" : "#656565"); }
  function isColoured(tag) { return !!tag.colour && tag.colour !== "#656565"; }
  function setLabel(card, label) {
    var t = splitLabel(label);
    var dot = $(".tagdot", card);
    if (t.name || isColoured(t)) card.setAttribute("data-label", label); else card.removeAttribute("data-label");
    if (!t.name) { if (dot) dot.remove(); return; }
    if (!dot) {
      dot = el("span", "tagdot");
      var n = $(".n", card);
      if (n) n.insertBefore(dot, n.firstChild); else card.appendChild(dot);
    }
    dot.title = "Tag: " + t.name;
    dot.style.background = t.colour || "";
    dot.textContent = "";
    dot.appendChild(el("span", "sr-only", "tag " + t.name));
  }
  function setManaValue(card, mv) {
    if (mv === null || mv === undefined || mv === "") card.removeAttribute("data-mv");
    else card.setAttribute("data-mv", String(mv));
    var custom = card.getAttribute("data-mv"), printed = card.getAttribute("data-cmc");
    var now = custom !== null ? custom : printed;
    var cell = $(".mv", card);
    if (cell) {
      cell.textContent = now === null ? "" : String(Number(now));
      if (now === null) {
        var dash = el("span", "unknown", "\u2013");
        dash.setAttribute("role", "img");
        dash.setAttribute("aria-label", "Not known");
        dash.title = "Not known";
        cell.appendChild(dash);
      }
      if (custom !== null && printed !== null) cell.title = "Custom mana value; printed " + Number(printed);
      else cell.removeAttribute("title");
    }
    var from = stackOf(card);
    if (grouping !== "mv" || !from || from === "Land") return;
    var to = now === null ? "No mana value" : Number(now) + " mana value";
    if (to === from) return;
    var focused = document.activeElement === card;
    $(".cards, .rows", mvStack(to)).appendChild(card);
    if (focused) card.focus();
    refreshStacks();
  }
  function mvStack(name) {
    var st = stackByName(name);
    if (st) return st;
    var rank = function (n) { return n === "Land" ? 1e6 : n === "No mana value" ? 2e6 : parseFloat(n); };
    st = makeStack(name);
    var after = $$(".stack", cards).filter(function (o) { return rank(o.getAttribute("data-group")) > rank(name); })[0];
    cards.insertBefore(st, after || null);
    return st;
  }
  var SWITCHES = {
    companion: { attr: "data-companion", action: "set_companion", field: "companion", what: "Companion" },
    back_face: { attr: "data-flipped", action: "set_back_face", field: "back_face", what: "Show back face" }
  };
  function companionMark(card, on) {
    var tile = card.classList.contains("c");
    var mark = card.querySelector(tile ? ".corner.comp" : ".compmark");
    if (on && !mark) {
      if (tile) {
        mark = el("span", "corner comp");
        mark.setAttribute("role", "img");
        mark.setAttribute("aria-label", "Companion");
        mark.title = "Companion";
        card.appendChild(mark);
      } else {
        mark = el("span", "compmark", "Companion");
        var n = card.querySelector(".n");
        if (n) n.insertAdjacentElement("afterend", mark); else card.appendChild(mark);
      }
    } else if (!on && mark) mark.remove();
  }
  function showFace(card, back) {
    var front = card.getAttribute("data-img"), rear = card.getAttribute("data-back");
    if (!front || !rear) return;
    $$("img", card).forEach(function (i) {
      var src = i.getAttribute("src");
      if (src === (back ? front : rear)) i.src = back ? rear : front;
    });
  }
  function drawSwitch(card, kind, on) {
    var attr = SWITCHES[kind].attr;
    if (on) card.setAttribute(attr, "1"); else card.removeAttribute(attr);
    if (kind === "companion") companionMark(card, on);
    if (kind === "back_face") showFace(card, on);
  }
  function switchRow(card, kind) {
    var sw = SWITCHES[kind], name = card.getAttribute("data-card") || "";
    var cur = card.hasAttribute(sw.attr), want = !cur;
    var set = function (on) { drawSwitch(card, kind, on); };
    var ch = { action: sw.action, card_name: name, zone: card.getAttribute("data-zone") || "main" };
    ch[sw.field] = want;
    var saying = "Saving " + sw.what.toLowerCase() + " for " + name + "…";
    var held = holdConfirmed(card, sw.what, function () { return cur; }), gen = held.gen;
    held.queued++;
    set(want);
    closeMenu();
    savingNote(saying, false, card, sw.what);
    background({
      card: card, what: sw.what,
      chain: held, to: want, plan: { changes: [ch], saying: saying },
      start: function () { return held.gen === gen ? this.plan : null; },
      saved: function () { held.state = want; },
      undo: function () {
        held.gen++;
        set(held.state);
        return name + ": " + sw.what.toLowerCase() + " is " + (held.state ? "on" : "off") + " again." +
          droppedNote(held, "Your later change of it was not sent.", "Your later changes of it were not sent.");
      },
      done: function () { held.queued--; releaseConfirmed(held); }
    });
  }
  var FINISH_CHOICES = ["Normal", "Foil", "Etched"];
  function finishWord(finish) { return finish.charAt(0).toUpperCase() + finish.slice(1).toLowerCase(); }
  function finishOf(card) { return finishWord(card.getAttribute("data-finish") || "Normal"); }
  function setFinishOf(card, to) {
    var name = card.getAttribute("data-card") || "", face = frontFace(name);
    var cur = finishOf(card);
    if (cur === to) return;
    var copies = $$(".c, .row", cards).filter(function (c) { return zoneOf(c) === "main" && frontFace(c.getAttribute("data-card")) === face; });
    var ch = changeFor(card, "set_finish");
    ch.finish = to.toLowerCase();
    if (ch.relation_id) copies = [card];
    var saying = "Saving " + name + ": " + to.toLowerCase() + "…";
    var held = holdConfirmed(card, "Finish", function () { return cur; }), gen = held.gen;
    held.queued++;
    var behind = function (what, finish) {
      var other = confirmedOf(card, what);
      if (other) other.state = Object.assign({}, other.state, { finish: finish });
    };
    copies.forEach(function (c) { setFinish(c, to); });
    closeMenu();
    savingNote(saying, false, card, "Finish");
    background({
      card: card, what: "Finish",
      chain: held, to: to, plan: { changes: [ch], saying: saying, note: "Saved. " + name + " is " + to.toLowerCase() + " now. Snapshot kept under History." },
      start: function () { return held.gen === gen ? this.plan : null; },
      saved: function () { held.state = to; behind("Printing", to); },
      undo: function () {
        held.gen++;
        copies.forEach(function (c) { setFinish(c, held.state); });
        behind("Printing", held.state);
        return name + " is " + held.state.toLowerCase() + " again." +
          droppedNote(held, "Your later finish change was not sent.", "Your later finish changes were not sent.");
      },
      done: function () { held.queued--; releaseConfirmed(held); }
    });
  }
  function manaValueForm(card) {
    var name = card.getAttribute("data-card") || "";
    var cur = card.getAttribute("data-mv");
    var form = el("form", "mvform");
    form.noValidate = true;
    var input = el("input", "");
    input.type = "number"; input.min = "0"; input.max = "15"; input.step = "1"; input.inputMode = "numeric";
    input.id = "mv-input"; input.autocomplete = "off";
    input.value = cur === null ? "" : cur;
    var own = card.getAttribute("data-cmc");
    var hint = el("p", "muted small", own ? "The card's own mana value is " + own + ". This one counts in this deck only." : "A custom value counts in this deck only.");
    hint.id = "mv-hint";
    input.setAttribute("aria-describedby", hint.id);
    var save = window.MtgBox.button("Save", "primary", null, { icon: "check" }); save.type = "submit";
    var clear = window.MtgBox.button("Clear", "btn");
    input.addEventListener("input", function () { box.note(""); });
    form.appendChild(boxField("Custom mana value", input)); form.appendChild(hint);
    var box = formBox(card, "Mana value of " + name, form, "mv-form", save, cur !== null ? [clear] : []);
    var send = function (value) {
      if (isCustom(card)) {
        var mine = customHold(card, "value");
        setManaValue(card, value);
        box.close();
        customSave(card, [{ action: "set_quantity", custom_card_id: customIdOf(card), mana_value: value }],
          "Saving the mana value of " + name + "…",
          [{ held: mine, to: value }]
        ).then(function (d) { if (d.applied) toast(value === null ? name + " uses its own mana value again." : "Mana value of " + name + " saved: " + value + "."); }, function () {  });
        return;
      }
      var ch = { action: "set_mana_value", card_name: name, mana_value: value, zone: card.getAttribute("data-zone") || "main" };
      var saying = "Saving the mana value of " + name + "…";
      var held = holdConfirmed(card, "Mana value", function () { return cur; }), gen = held.gen;
      held.queued++;
      setManaValue(card, value);
      box.close();
      savingNote(saying, false, card, "Mana value");
      background({
        card: card, what: "Mana value",
        chain: held, to: value === null ? null : String(value), plan: { changes: [ch], saying: saying },
        start: function () { return held.gen === gen ? this.plan : null; },
        saved: function () { held.state = value === null ? null : String(value); },
        undo: function () {
          held.gen++;
          var back = held.state;
          setManaValue(card, back);
          return name + " is back to " + (back === null ? "its own mana value" : back) + "." +
            droppedNote(held, "Your later mana value for it was not sent.", "Your later mana values for it were not sent.");
        },
        done: function () { held.queued--; releaseConfirmed(held); }
      });
    };
    form.addEventListener("submit", function (e) {
      stop(e);
      var v = input.value.trim();
      if (!/^\d{1,2}$/.test(v) || Number(v) > 15) { box.fieldError(input, "Enter a whole number from 0 to 15."); return; }
      if (cur !== null && Number(cur) === Number(v)) { box.close(); return; }
      send(Number(v));
    });
    clear.addEventListener("click", function (e) { stop(e); send(null); });
    input.focus();
  }
  function refreshStacks() {
    $$(".stack", cards).forEach(function (st) {
      var items = $$(".c, .row", st);
      if (!items.length) { st.remove(); return; }
      var qty = 0, price = 0, priced = false;
      items.forEach(function (c) {
        var n = qtyOf(c);
        qty += n;
        var p = parseFloat(c.getAttribute("data-price"));
        if (!isNaN(p)) { price += p * n; priced = true; }
      });
      var meta = $(".stackhead .meta", st);
      if (meta) meta.textContent = qty + (qty === 1 ? " card" : " cards") + "\u00a0· " + (priced && price ? money(price) : "not\u00a0priced");
    });
  }
  function swapHtml(selector, html, insertInto, before) {
    var old = $(selector);
    if (old) {
      if (html) old.outerHTML = html; else old.remove();
      return;
    }
    if (!html) return;
    var holder = $(insertInto);
    if (!holder) return;
    var tpl = document.createElement("template");
    tpl.innerHTML = html;
    var anchor = before ? $(before, holder) : null;
    holder.insertBefore(tpl.content, anchor);
  }
  function drawStats(d) {
    var st = d.stats || {};
    if (d.banner_html !== undefined) swapHtml(".banner .legal", d.banner_html, ".banner .row:nth-of-type(2)", ".banner .row:nth-of-type(2) > span:nth-child(2)");
    if (d.checks_html !== undefined) swapHtml(".stats .checks", d.checks_html, ".stats .side", ".legality, .bracket");
    if (d.legality_html !== undefined) swapHtml(".stats .legality", d.legality_html, ".stats .side", ".bracket");
    $$(".banner .row > span").forEach(function (sp) {
      var t = sp.textContent;
      if (/^Size:/.test(t) && st.card_count !== undefined) sp.textContent = "Size: " + st.card_count;
      else if (/distinct cards?$/.test(t) && st.distinct !== undefined) sp.textContent = window.MtgText ? window.MtgText.plural(st.distinct, "distinct card") : st.distinct + " distinct cards";
      else if (/^[\d,]+ cards?$/.test(t) && sp.classList.contains("sm") && st.card_count !== undefined) sp.textContent = window.MtgText ? window.MtgText.plural(st.card_count, "card") : st.card_count + " cards";
      else if (/^Est cost:/.test(t) && st.price_total !== undefined && st.price_total !== null) { var b = $("b", sp); if (b) setCost(b, st); }
      else if (/^Salt sum:/.test(t) && st.salt_total !== undefined) {
        sp.hidden = !(Number(st.salt_total) > 0);
        var s2 = $("b", sp); if (s2 && st.salt_total !== null) s2.textContent = st.salt_text || Number(st.salt_total).toFixed(1);
      }
    });
    var when = $(".banner .row > span > time.ui-when");
    if (when && d.updated_html) {
      when.outerHTML = d.updated_html;
      if (window.MtgText && window.MtgText.refreshTimes) window.MtgText.refreshTimes();
    }
    var tiles = $$(".stats .tiles .tile");
    if (tiles[0] && st.card_count !== undefined) $("b", tiles[0]).textContent = String(st.card_count);
    if (tiles[1] && st.land_count !== undefined) $("b", tiles[1]).textContent = String(st.land_count);
    if (tiles[2] && st.price_total !== undefined && st.price_total !== null) setCost($("b", tiles[2]), st);
    var last = tiles[3] && $("b", tiles[3]);
    var two = last && / of /.test(last.textContent), n = last && (st.priced_cards === undefined ? parseInt(last.textContent, 10) : st.priced_cards);
    if (last && !isNaN(n)) last.textContent = n + (two ? " of " + (st.distinct === undefined ? last.textContent.split(" of ")[1] : st.distinct) : "");
  }
  function setCost(b, st) {
    if (!b || st.priced_cards === undefined && $(".unpriced, .unpriced-cap", b)) return;
    var cost = b.closest(".banner .cost");
    if (cost) cost.hidden = st.priced_cards === 0;
    b.textContent = "";
    if (st.priced_cards === 0 && !cost) {
      var d = document.createElement("span"); d.className = "unpriced-big"; d.setAttribute("aria-hidden", "true");
      d.textContent = "\u2014";
      var c = document.createElement("span"); c.className = "unpriced-cap"; c.textContent = "Not priced yet";
      b.appendChild(d); b.appendChild(c);
    } else if (st.priced_cards === 0) {
      var u = document.createElement("span");
      u.className = "muted unpriced"; u.title = "No prices from Archidekt yet"; u.textContent = "Not priced yet";
      b.appendChild(u);
    } else b.textContent = money(st.price_total);
  }
  function looksLike(card, r) {
    var is = savedOf(card);
    return is.set.toUpperCase() === (String(r.set_code || "") + " " + (r.collector_number || "")).trim().toUpperCase() && is.finish === finishWord(r.finish || "Normal");
  }
  function drawRows(rows, names, adds, saved, added) {
    var left = (rows || []).slice();
    var known = $$(".c, .row", cards).concat(leaving).filter(function (c) { return !isCustom(c); });
    var pull = function (fits) {
      for (var i = 0; i < left.length; i++) if (fits(left[i])) return left.splice(i, 1)[0];
      return null;
    };
    var only = null;
    var take = function (card) {
      var rel = card.getAttribute("data-rel"), face = frontFace(card.getAttribute("data-card"));
      var free = function (r) {
        return frontFace(r.name) === face && !known.some(function (c) { return c !== card && c.getAttribute("data-rel") === String(r.relation_id); });
      };
      var back = function (r) {
        return !!adds && adds.indexOf(face) >= 0 && !looksLike(card, r) &&
          (removedCards[face] || []).some(function (k) { return looksLike(k.card, r) && zoneOf(k.card) === r.zone; });
      };
      var own = rel && pull(function (r) { return String(r.relation_id) === rel; });
      if (own) return own;
      only = left.filter(free).length === 1 ? card : null;
      var near = function (r) { return free(r) && !back(r) && r.zone === zoneOf(card); };
      return pull(function (r) { return near(r) && looksLike(card, r); }) || pull(near) || pull(function (r) { return free(r) && !back(r); });
    };
    var rels = left.map(function (r) { return String(r.relation_id); });
    var ours = (saved || []).filter(function (ch) { return ch.action === "set_printing" && ch.relation_id; }).map(function (ch) { return String(relNow(ch.relation_id)); });
    var lone = function (card) {
      var face = frontFace(card.getAttribute("data-card"));
      return known.every(function (c) { return c === card || frontFace(c.getAttribute("data-card")) !== face || rels.indexOf(c.getAttribute("data-rel")) >= 0; });
    };
    var place = function (card, r, busy, same) {
      var fresh = !!adds && adds.indexOf(frontFace(r.name)) >= 0 && (!added || added.indexOf(r.relation_id) >= 0);
      var sure = same || !fresh && only === card && known.indexOf(card) >= 0 && lone(card) && (ours.indexOf(card.getAttribute("data-rel")) >= 0 || sameAs(card, r, rows));
      var own = function (what) { return busy ? confirmedOf(card, what) : null; };
      var step = busy ? stepOf(card) : null, moved = own("Move"), finish = own("Finish"), printing = own("Printing"), value = own("Mana value");
      var made = r.set_code ? { set: String(r.set_code).toUpperCase() + " " + (r.collector_number || ""), img: r.image || "", price: r.price } : {};
      if (step) rebase(step, r.qty); else setQty(card, r.qty);
      if (finish && r.finish) finish.state = finishWord(r.finish);
      if (printing) printing.state = Object.assign({}, printing.state, made, r.finish ? { finish: finishWord(r.finish) } : {});
      if (r.finish && !finish && !printing) setFinish(card, r.finish);
      if (r.label !== undefined) setLabel(card, r.label);
      if (r.mana_value !== undefined && value) value.state = r.mana_value === null ? null : String(r.mana_value);
      else if (r.mana_value !== undefined) setManaValue(card, r.mana_value);
      Object.keys(SWITCHES).forEach(function (kind) {
        var held = own(SWITCHES[kind].what), on = r[SWITCHES[kind].field];
        if (on === undefined) return;
        if (held) held.state = on; else if (card.hasAttribute(SWITCHES[kind].attr) !== on) drawSwitch(card, kind, on);
      });
      if (r.notes !== undefined) { if (r.notes) card.setAttribute("data-notes", r.notes); else card.removeAttribute("data-notes"); }
      if (r.set_code && !printing) showPrinting(card, made);
      if (r.relation_id !== null && r.relation_id !== undefined) {
        var old = card.getAttribute("data-rel"), rel = String(r.relation_id);
        if (old && old !== rel && sure) newRel[old] = rel;
        delete newRel[rel];
        delete countDoubts[rel];
        card.setAttribute("data-rel", rel);
      }
      var cat = (r.categories && r.categories[0]) || "";
      if (moved) {
        if (cat && cat !== moved.state.spot.attrs[0]) moved.state = { cat: cat, spot: spotIn(moved.state.spot, cat, r.categories, r.zone, card) };
        return;
      }
      card.setAttribute("data-zone", r.zone);
      card.setAttribute("data-cat", cat);
      if (r.categories && r.categories.length > 1) card.setAttribute("data-allcats", JSON.stringify(r.categories));
      else card.removeAttribute("data-allcats");
      card.classList.toggle("side", r.zone === "side" && card.classList.contains("row"));
      var place = cat || r.stack || "";
      if (byCategory && place && stackOf(card) !== place) {
        var st = ensureStack(place);
        if (st) $(".cards, .rows", st).appendChild(card);
      }
    };
    names.forEach(function (name) {
      $$(".c, .row", cards).filter(function (c) { return frontFace(c.getAttribute("data-card")) === name; }).forEach(function (card) {
        var r = take(card);
        missing = missing.filter(function (c) { return c !== card; });
        if (waits(card)) { if (r) place(card, r, true); else missing.push(card); return; }
        if (r) { place(card, r); return; }
        keepRemoved(card, stackOf(card));
        card.remove();
      });
    });
    leaving.forEach(function (card) {
      if (card.isConnected || names.indexOf(frontFace(card.getAttribute("data-card"))) < 0) return;
      var r = take(card);
      if (r) place(card, r, true); else missing.push(card);
    });
    left.forEach(function (r) {
      var kept = removedCards[frontFace(r.name)] || [], alike = kept.filter(function (k) { return looksLike(k.card, r) && zoneOf(k.card) === r.zone; });
      var filed = alike.filter(function (k) { return (k.card.getAttribute("data-cat") || "") === ((r.categories && r.categories[0]) || ""); });
      if (filed.length) alike = filed;
      var was = alike[alike.length - 1] || kept[kept.length - 1];
      if (was) kept.splice(kept.indexOf(was), 1);
      var card = was ? was.card : (adds && adds.indexOf(frontFace(r.name)) >= 0 ? newCard(r) : null);
      if (!card) return;
      var home = (r.categories && r.categories[0]) || (was && was.home);
      var st = (r.stack && (ensureStack(r.stack, true) || stackByName(r.stack)))
        || (home && (ensureStack(home) || stackByName(home))) || (was && stackByName(was.home)) || $(".stack", cards);
      if (!st) return;
      var list = $(".cards, .rows", st), vf = $("#viewform");
      var byName = !vf || !vf.elements.sort || vf.elements.sort.value === "name";
      var next = byName && !was ? $$(".c, .row", list).filter(function (c) {
        return (c.getAttribute("data-name") || "") > (card.getAttribute("data-name") || "");
      })[0] : null;
      list.insertBefore(card, next || null);
      place(card, r, false, alike.length > 0 && !kept.length && !!adds && adds.indexOf(frontFace(r.name)) >= 0 && sameFace(rows, r.name).length === 1);
    });
    hiddenAfter(rows, names);
    refreshStacks();
  }
  function addsOf(changes) {
    return changes.filter(function (ch) { return ch.action === "add"; }).map(function (ch) { return frontFace(ch.card_name); });
  }
  function namesOf(changes) {
    var seen = Object.create(null);
    return changes.map(function (ch) { return frontFace(ch.card_name); }).filter(function (n) { if (seen[n]) return false; seen[n] = true; return true; });
  }
  function withWas(list, other) {
    return list.map(function (ch) {
      var o = ch.relation_id && other.filter(function (x) { return x.action === ch.action && x.relation_id === ch.relation_id; })[0];
      return !o || ["add", "remove", "set_quantity"].indexOf(ch.action) >= 0 ? ch : Object.assign({}, ch, { was: without(without(o, "was"), "card_name") });
    });
  }
  function undoSteps(list) {
    var first = [], again = [], after = [];
    var clash = function (step, ch) { return step.some(function (o) { return sameRow(o, ch); }); };
    list.forEach(function (ch) {
      var late = ["set_label", "set_mana_value", "set_companion", "set_back_face"].indexOf(ch.action) >= 0;
      if (!late && !(ch.action === "add" && clash(first, ch))) { first.push(ch); return; }
      var steps = late ? after : again, free = steps.filter(function (step) { return !clash(step, ch); })[0];
      if (free) free.push(ch); else steps.push([ch]);
    });
    return [first].concat(again, after).filter(function (s) { return s.length; });
  }
  var newRel = Object.create(null), past = [], future = [], histBusy = false, pickAgain = function () {};
  var undoBtnEl = null, redoBtnEl = null;
  function syncHist() {
    if (undoBtnEl) { undoBtnEl.hidden = !past.length; undoBtnEl.disabled = histBusy || bgBusy(); }
    if (redoBtnEl) { redoBtnEl.hidden = !future.length; redoBtnEl.disabled = histBusy || bgBusy(); }
    pickAgain();
  }
  function relNow(rel) {
    for (var i = 0; i < 100 && newRel[rel]; i++) rel = newRel[rel];
    return Number(rel);
  }
  function countRow(ch) {
    var row = savedRows(ch.card_name, ch.zone === "side" ? "side" : "main").filter(function (c) {
      return !ch.relation_id || Number(c.getAttribute("data-rel")) === relNow(ch.relation_id);
    });
    return row.length === 1 ? row[0] : null;
  }
  function countOf(ch) {
    var row = countRow(ch);
    return row ? savedOf(row).qty : 0;
  }
  function shifted(changes, from, back) {
    return changes.map(function (ch) {
      var was = ch.action === "set_quantity" && !ch.grew && from(ch), now = was && countOf(ch);
      var low = back && ch.quantity < was ? Math.min(now, ch.quantity) : 1;
      return now && now !== was ? Object.assign({}, ch, { quantity: Math.max(low, ch.quantity + now - was) }) : ch;
    });
  }
  function sameRow(a, b) {
    return frontFace(a.card_name) === frontFace(b.card_name) && (a.zone || "main") === (b.zone || "main") &&
      (!a.relation_id || !b.relation_id || a.relation_id === b.relation_id);
  }
  function countAfter(inv, changes) {
    if (inv.action !== "set_quantity") return 0;
    if (inv.to) return inv.to;
    return changes.reduce(function (n, ch) {
      if (!sameRow(inv, ch)) return n;
      return ch.action === "set_quantity" ? ch.quantity : ch.action === "add" ? n + (ch.quantity || 1) : n;
    }, inv.quantity);
  }
  var OLDER = " Older changes can't be undone here any more: History has them.";
  function joinedSaid(joined) {
    var names = joined.map(function (j) { return j.name; }).filter(function (name, i, all) { return all.indexOf(name) === i; });
    return names.length ? " The copies of " + names.join(" and ") + " are in one row now, not in a row of their own." + OLDER : "";
  }
  function record(changes, inverse, group) {
    var had = past.length;
    future = [];
    if (inverse && inverse.length) {
      past.push({ changes: changes, inverse: inverse, group: group, after: inverse.map(function (inv) { return countAfter(inv, changes); }) });
      if (past.length > 50) past = past.slice(1).filter(function (entry) { return !past[0].group || entry.group !== past[0].group; });
    } else past = [];
    syncHist();
    return had && !past.length ? OLDER : "";
  }
  function historyLink() {
    var hist = el("a", "btn", "History");
    hist.href = "/history?deck_id=" + enc(deckId);
    return hist;
  }
  function histButton(label, fn) {
    var b = el("button", "btn", label);
    b.type = "button";
    b.setAttribute("data-hist", "");
    b.addEventListener("click", function () { if (histBusy || saving || bgBusy()) return; b.disabled = true; fn(); });
    return b;
  }
  function unsure(err) { return !!err && (!!err.unsure || !!err.answer); }
  function elsewhere(err) { return !!err && !!err.gone && !!err.answer && !err.unsure; }
  function goesSaid(cut, entry, what) {
    var more = goesOn(what === "Undo" ? past : future, entry.group);
    return (more ? " " + what + " goes on with the other cards of that change." : "") + (cut ? OLDER : "");
  }
  function changeTo(changes) {
    var n = namesOf(changes).length;
    return "Change to " + (n === 1 ? changes[0].card_name : n + " cards");
  }
  function replayFault(err, what) {
    if (!err || err.cancelled || err.answer || err.unknown) return err;
    var out = new Error(notSavedText(what, err));
    out.signedOut = err.signedOut;
    return out;
  }
  function joinedBy(before, d, adds, made) {
    var out = [];
    if (!d || !d.rows || d.stale) return out;
    adds.forEach(function (ch) {
      var all = adds.reduce(function (n, o) { return n + (sameRow(o, ch) ? o.quantity || 1 : 0); }, 0);
      var mine = sameFace(d.rows, ch.card_name).filter(function (r) { return r.zone === (ch.zone || "main"); });
      var fresh = newOnes(mine, before, d.new_rows).filter(function (r) { return r.qty === (ch.quantity || 1) || r.qty === all; });
      var ours = fresh.length ? fresh : mine.filter(function (r) { return made.indexOf(String(r.relation_id)) >= 0; });
      var now = ch.row ? relNow(ch.row) : 0, at = ch.row;
      if (ch.row && ours.length === 1 && Number(ours[0].relation_id) !== now && !mine.some(function (r) { return Number(r.relation_id) === now; })) newRel[now] = String(ours[0].relation_id);
      if (ch.row && mine.length && ours.length !== 1) {
        while (newRel[at] && Number(newRel[at]) !== now) at = newRel[at];
        delete newRel[at];
      }
      fresh.forEach(function (r) { made.push(String(r.relation_id)); });
      if (ch.row && mine.length && !fresh.length) out.push({ name: ch.card_name, ours: ours.length === 1 });
    });
    return out;
  }
  function replay(changes, made, entry) {
    var tried = entry.tried || {};
    return replayRead(changes, made, tried, !!entry.tried).then(function (d) { entry.tried = null; return d; }, function (err) {
      if (!err || !err.notSent) entry.tried = tried;
      throw err;
    });
  }
  function mostBack(added, own, rows, whole) {
    var exact = added.lines.every(function (l) { return !!l.set; }), kinds = Object.create(null), clear = true;
    var sum = function (list) { return list.reduce(function (n, one) { return n + one; }, 0); };
    var inOrder = function (list) { return list.slice().sort(function (a, b) { return a - b; }).join(); };
    var kindOf = function (finish, set) {
      var key = finish + (exact ? " " + set : "");
      return kinds[key] || (kinds[key] = { lines: [], rows: [], all: 0, vague: false });
    };
    var kindOfRow = function (r) { return kindOf(finishWord(r.finish || "Normal"), printKey(r)); };
    added.lines.forEach(function (l) {
      var kind = kindOf(l.finish, l.set);
      kind.lines.push(l.n);
      kind.all += l.n;
    });
    added.grown.forEach(function (g) {
      var row = rows.filter(function (r) { return r.relation_id === relNow(g.rel); })[0], kind = row && kindOfRow(row);
      if (!kind || finishWord(row.finish || "Normal") !== "Normal" && added.lines.some(function (l) { return l.plain && l.n === g.n; })) clear = false;
      if (!kind) return;
      var at = kind.lines.indexOf(g.n);
      kind.all -= g.n;
      if (at >= 0 && !kind.vague) kind.lines.splice(at, 1); else kind.vague = true;
    });
    own.forEach(function (r) { kindOfRow(r).rows.push(r.qty); });
    var rest = added.lines.map(function (l) { return l.n; }), vague = false, total = sum(rest);
    added.grown.forEach(function (g) {
      total -= g.n;
      if (rest.indexOf(g.n) >= 0) rest.splice(rest.indexOf(g.n), 1); else vague = true;
    });
    var held = own.map(function (r) { return r.qty; });
    var asAdded = whole && sum(held) === total && (vague || held.length < rest.length || inOrder(held) === inOrder(rest));
    Object.keys(kinds).forEach(function (key) {
      var kind = kinds[key], n = kind.rows.length, lines = kind.lines.length;
      if (kind.vague && kind.all === 0) { kind.lines = []; kind.vague = false; lines = 0; }
      if (kind.all < 0 || !(!kind.vague && n === lines || whole && n > 0 && n < lines)) clear = false;
    });
    return function (r) {
      var kind = kindOfRow(r);
      if (!clear) return asAdded ? r.qty : added.least;
      if (kind.rows.length === 1) return kind.all;
      if (kind.vague || kind.rows.length < kind.lines.length ? sum(kind.rows) === kind.all : inOrder(kind.rows) === inOrder(kind.lines)) return r.qty;
      return kind.vague ? added.least : kind.lines.every(function (l) { return l === kind.lines[0]; }) ? kind.lines[0] : 0;
    };
  }
  function takeBack(ch, rows) {
    if (!ch.before) return { send: [ch], took: 0 };
    var plain = ["among", "added", "before", "grew"].reduce(without, ch), least = Math.min;
    var row = ch.relation_id && rowOf({ card_name: ch.card_name, relation_id: relNow(ch.relation_id) }, rows);
    if (ch.action === "set_quantity") {
      if (!row || row.qty < ch.to) return { refuse: [Object.assign(plain, { seen: ch.to, read: true })], took: 0 };
      return { send: [Object.assign(plain, { quantity: row.qty - ch.grew, seen: row.qty, read: true })], took: ch.grew };
    }
    if (!ch.among) return row ? { send: [plain], took: least(row.qty, ch.made) } : { refuse: [plain], took: 0 };
    if (!ch.among.length) return { send: [plain], took: ch.made };
    var among = ch.among.map(relNow), own = sameFace(rows, ch.card_name).filter(function (r) { return among.indexOf(r.relation_id) >= 0; });
    var most = among.length === 1 ? function () { return ch.made; } : mostBack(ch.added, own, rows, among.every(function (rel) { return rows.some(function (r) { return r.relation_id === rel; }); }));
    var send = own.filter(function (r) { return r.zone === (ch.zone || "main") && most(r) > 0; }).map(function (r) {
      return Object.assign({}, plain, { relation_id: r.relation_id, made: least(r.qty, most(r)) });
    });
    if (!send.length) return { refuse: [Object.assign(plain, { made: -1 })], took: 0 };
    return { send: send, took: send.reduce(function (n, c) { return n + c.made; }, 0) };
  }
  function stayedRows(changes, plans, rows) {
    var out = Object.create(null);
    changes.forEach(function (first) {
      var face = frontFace(first.card_name);
      if (!first.before || out[face]) return;
      var missing = 0, took = Object.create(null), known = Object.create(null), hidden = first.before.hidden;
      changes.forEach(function (ch, i) {
        if (!ch.before || frontFace(ch.card_name) !== face) return;
        missing += (ch.action === "set_quantity" ? ch.grew : ch.made) - plans[i].took;
        (plans[i].send || []).forEach(function (c) { if (c.relation_id) took[relNow(c.relation_id)] = (took[relNow(c.relation_id)] || 0) + (c.action === "set_quantity" ? ch.grew : c.made); });
      });
      Object.keys(first.before.rows).forEach(function (rel) { known[relNow(rel)] = first.before.rows[rel]; });
      var strange = 0, more = sameFace(rows, first.card_name).reduce(function (n, r) {
        var left = r.qty - (took[r.relation_id] || 0);
        if (known[r.relation_id] !== undefined) return n + Math.max(0, left - known[r.relation_id]);
        if (took[r.relation_id]) return n + Math.max(0, left);
        strange += left;
        return n;
      }, 0) + Math.max(0, strange - hidden);
      out[face] = { n: Math.min(missing, more), name: first.card_name };
    });
    Object.keys(out).forEach(function (face) { if (out[face].n <= 0) delete out[face]; });
    return out;
  }
  function replayRead(changes, made, tried, again) {
    if (!changes.some(function (ch) { return ch.among || ch.grew || ch.made && ch.relation_id; })) return replayNow(changes, made, tried, again);
    saving = true;
    return readRows(namesOf(changes)).then(function (d) { saving = false; return d; }, function (err) { saving = false; throw err; }).then(function (d) {
      var done = Object.create(null), stay = [], left = Object.create(null), asked = namesOf(changes);
      var plans = changes.map(function (ch) { return takeBack(ch, d.rows); });
      changes.forEach(function (ch, i) {
        var row = ch.grew && plans[i].send && rowOf({ card_name: ch.card_name, relation_id: relNow(ch.relation_id) }, d.rows);
        if (!row || row.qty <= ch.to) return;
        var face = frontFace(ch.card_name);
        if (!left[face]) left[face] = { n: 0, name: ch.card_name };
        left[face].n += row.qty - ch.to;
      });
      var sure = plans.some(function (p) { return !!p.send; }), moved = sure ? stayedRows(changes, plans, d.rows) : Object.create(null);
      Object.keys(moved).forEach(function (face) { stay.push({ moved: moved[face].n + "\u00a0" + moved[face].name }); });
      changes = plans.reduce(function (all, p) { return all.concat(p.send || (sure ? [] : p.refuse)); }, []);
      var drawn = $$(".c, .row", cards).map(function (c) { return c.getAttribute("data-rel"); });
      drawRows(d.rows.filter(function (r) { return drawn.indexOf(String(r.relation_id)) >= 0 || inFilter(r); }), asked, asked, null, []);
      hiddenAfter(d.rows, asked);
      drawStats(d);
      if (menu && !menuCard.isConnected) closeMenu();
      return replayNow(changes.map(function (ch) {
        if (!ch.made || !ch.relation_id) return ch;
        var rel = relNow(ch.relation_id), row = rowOf({ card_name: ch.card_name, relation_id: rel }, d.rows), now = Object.assign({}, ch);
        var ours = changes.reduce(function (n, o) { return n + (o.made && o.relation_id && relNow(o.relation_id) === rel ? o.made : 0); }, 0);
        var sent = tried[rel];
        delete now.made;
        if (row) { now.seen = row.qty; now.read = true; }
        if (!row || row.qty <= ours && !(sent && row.qty === sent.quantity)) return now;
        if (done[rel]) return null;
        done[rel] = true;
        if (!sent || row.qty !== sent.quantity) sent = tried[rel] = { quantity: row.qty - ours, seen: row.qty };
        now.action = "set_quantity";
        now.quantity = sent.quantity;
        now.seen = sent.seen;
        var face = frontFace(ch.card_name);
        if (!left[face]) left[face] = { n: 0, name: ch.card_name };
        left[face].n += sent.quantity;
        return now;
      }).filter(Boolean), made, tried, again).then(function (out) {
        Object.keys(left).forEach(function (face) {
          var n = left[face].n - (moved[face] ? moved[face].n : 0);
          if (n > 0) stay.push(copies(n) + " of " + left[face].name);
        });
        out.stay = stay;
        return out;
      });
    });
  }
  function replayNow(changes, made, tried, again) {
    var since = null, asked = changes;
    var adds = changes.filter(function (ch) { return ch.action === "add"; });
    var before = $$(".c, .row", cards).concat(leaving).map(function (c) { return c.getAttribute("data-rel"); });
    var lost = "";
    changes = changes.map(function (ch) {
      var now = Object.assign({}, ch);
      delete now.row;
      delete now.made;
      delete now.look;
      delete now.before;
      delete now.grew;
      var rows = now.relation_id || now.action === "add" ? [] : savedRows(now.card_name, now.zone || "main");
      if (ch.made && (rows.length !== 1 || savedOf(rows[0]).qty !== ch.made)) lost = ch.card_name;
      if (now.relation_id) now.relation_id = relNow(now.relation_id);
      else if (rows.length === 1 && rowRel(rows[0])) now.relation_id = rowRel(rows[0]);
      if (now.action === "set_quantity" && now.relation_id && !ch.read) now.seen = countOf(now) || undefined;
      if (now.action === "remove" && !ch.read) delete now.seen;
      if (now.action === "add" && now.rows_left) now.rows_left = now.rows_left.map(relNow).concat(made.map(Number));
      else if (now.action === "add") {
        var key = countKey(now), base = countBase(now);
        if (again && tried[key] !== undefined && tried[key] !== base) since = since || now;
        now.seen = seenNow(now);
        tried[key] = base;
      }
      delete now.read;
      return now;
    });
    if (lost) return Promise.reject(Object.assign(new Error("the page can't tell which row of " + lost + " it added; reload the page"), { code: "not_found" }));
    if (since) return addedSince(since, namesOf(changes)).catch(function (err) {
      if (err.answer) { drawRows(err.answer.rows, namesOf(changes), addsOf(changes)); drawStats(err.answer); }
      delete err.answer;
      err.code = "invalid";
      throw err;
    });
    var job = { adds: changes.filter(function (ch) { return ch.action === "add"; }) };
    if (changes.length === 1 && changes[0].action === "set_quantity") {
      job.card = countRow(changes[0]);
      job.by = job.card ? changes[0].quantity - savedOf(job.card).qty : 0;
    }
    addJobs.push(job);
    return saveEdit(changes, null, { replay: true }).catch(function (err) {
      if (!never(err) || unsure(err) || !/exactly as it is/.test(err.message)) throw err;
      return readRows(namesOf(changes)).then(function (d) { drawRows(d.rows, namesOf(changes)); drawStats(d); return d; }, function () { return {}; });
    }).then(function (d) {
      addsEnd(job);
      ((d && d.back_rows) || []).forEach(function (at) {
        var row = asked[at[0]] && asked[at[0]].row, rel = String(at[1]);
        made.push(rel);
        if (row && String(relNow(row)) !== rel) { delete newRel[rel]; newRel[relNow(row)] = rel; }
      });
      return { skipped: ((d && d.already) || []).join(" and "), one: ((d && d.already) || []).length === 1, answer: d || {}, read: !!d && !!d.rows && !(d.stale && adds.length), there: !!d && !!d.there && adds.length > 0 && (again || namesOf(adds).map(function (n) { return adds.filter(function (ch) { return frontFace(ch.card_name) === n; })[0].card_name; }).join(" and ") + (namesOf(adds).length === 1 ? " is" : " are")), joined: d && d.there ? [] : joinedBy(before, d, adds.filter(function (ch) { return ((d && d.already) || []).indexOf(ch.card_name) < 0; }), made) }; }, function (err) { addsEnd(job); throw err; });
  }
  function never(err) { return !!err && !err.answered && (err.code === "invalid" || err.code === "not_found"); }
  function sayHist(text, opts) {
    opts.hist = true;
    var free = !bgBusy() && !customBusy();
    if (free && !opts.rest) { toast(text, opts); return; }
    if (!free) opts.actions = opts.actions.filter(function (a) { return !isHist(a); });
    faultToast(text, opts);
  }
  function forgetHist(err, tried) {
    if (!unread || (err && err.cancelled)) return;
    unread.parts = unread.parts.filter(function (p) {
      if (p.rest && p.rest !== tried && past.indexOf(p.rest) >= 0) return true;
      return p.entry ? !p.entry.undone || sameGroup(past, p.entry.group).length : !p.hist || (err && !p.error);
    });
    if (!unread.parts.length) unread = null;
  }
  function histButtonsOn() { if (toastEl) $$("[data-hist]", toastEl).forEach(function (b) { b.disabled = false; }); }
  function replayed(done, unread, joined, again, fn, there, stay) {
    forgetHist();
    var moved = (stay || []).filter(function (s) { return s.moved; }).map(function (s) { return s.moved; });
    stay = (stay || []).filter(function (s) { return !s.moved; });
    if (moved.length) done += " " + moved.join(" and ") + " stayed: changed somewhere else since.";
    if (stay.length) done += " " + stay.join(" and ") + " stayed: that change didn't " + (done === "Redone." ? "take " : "add ") + (stay.length === 1 && /^1\s/.test(stay[0]) ? "it" : "them") + (done === "Redone." ? " out." : ".");
    if (there && there.part) { sayHist("Undone in part. " + there.part + " already back in the deck, so nothing was added there.", { warn: true, sticky: true, actions: [historyLink()] }); return; }
    if (there && there !== true) { sayHist(there + " already back in the deck; nothing was changed.", { warn: true, sticky: true, actions: [historyLink()] }); return; }
    if (there) { sayHist("The deck shows the copies already, maybe from the first try, so nothing was sent again; check the count.", { warn: true, sticky: true, actions: [historyLink()] }); return; }
    if (unread) { sayHist(done + (joined.length ? OLDER : "") + " The deck could not be read again; reload the page to see it.", { warn: true, sticky: true, actions: [reloadAction()] }); return; }
    (moved.length || stay.length || joined.length ? sayHist : toast)(done + (joinedSaid(joined) || " Snapshots are under History."),
      { warn: joined.length > 0, actions: (again ? [histButton(again, fn)] : []).concat(historyLink()) });
  }
  var bulkSaid = function () {}, groups = 0, grouped = null;
  function sameGroup(list, group) { return list.filter(function (entry) { return !!group && entry.group === group; }); }
  function goesOn(list, group) { return sameGroup(list.slice(-1), group).length > 0; }
  var undos = 0;
  function undoLast() {
    if (histBusy || saving || bgBusy() || !past.length) return;
    histBusy = true;
    undos++;
    going("Undoing…");
    bulkSaid();
    undoPart({ n: 0, wrote: 0, unread: false, there: false, joined: [], stay: past[past.length - 1].stay || [], noRedo: false });
  }
  function undoPart(run) {
    var entry = past.pop(), done = 0, there = false, steps = entry.left || undoSteps(shifted(withWas(entry.inverse, entry.changes), function (ch) { return entry.after[entry.inverse.indexOf(ch)]; }, true)).concat(entry.filed ? undoSteps(withWas(entry.filed.inverse, entry.filed.changes)) : []);
    if (!entry.left) { entry.made = []; entry.joined = []; }
    syncHist();
    steps.reduce(function (p, step) {
      return p.then(function () { return replay(step, entry.made, entry).then(function (d) { done++; run.unread = run.unread || !d.read; there = there || d.there || (d.skipped && d.skipped + (d.one ? " is" : " are")); if (!d.there) run.wrote++; run.stay = run.stay.concat(d.stay || []); entry.joined = entry.joined.concat(d.joined);
        if (!d.read && step.some(function (ch) { return ch.row; })) entry.joined.push({ name: step[0].card_name, ours: false }); }); });
    }, Promise.resolve()).then(function () {
      entry.undone = true;
      entry.stay = null;
      entry.left = null;
      if (entry.joined.length) past = sameGroup(past, entry.group);
      run.joined = run.joined.concat(entry.joined);
      run.there = run.there || there;
      if (entry.joined.every(function (j) { return j.ours; }) && !there && !run.stay.some(function (s) { return s.moved; })) future.push(entry); else run.noRedo = true;
      if (goesOn(past, entry.group)) {
        sameGroup(past, entry.group).forEach(function (e) { e.half = true; });
        run.n++;
        undoPart(run);
        return;
      }
      histBusy = false;
      going("");
      if (run.noRedo) future = [];
      syncHist();
      replayed("Undone.", run.unread, run.joined, future.length ? "Redo" : "", redoLast, run.there && run.there !== true && run.wrote ? { part: run.there } : run.there, run.stay);
    }).catch(function (err) {
      histBusy = false;
      going("");
      var begun = done || !!entry.left, had = past.length;
      entry.stay = run.stay;
      if (entry.joined.length) past = sameGroup(past, entry.group);
      if (run.noRedo) future = [];
      var tail = joinedSaid(run.joined.concat(entry.joined)) || (unsure(err) && had ? OLDER : "");
      if (elsewhere(err)) {
        var both = run.joined.concat(entry.joined), left = sameGroup(past, entry.group), cut = past.length > left.length;
        past = left;
        future = sameGroup(future, entry.group);
        tail = joinedSaid(both) + goesSaid(cut && !both.length, entry, "Undo");
      } else if (unsure(err)) { past = []; future = []; } else {
        if (begun || (never(err) && steps.length > 1)) { entry.left = steps.slice(never(err) ? done + 1 : done); future = []; }
        if (!never(err) || (entry.left && entry.left.length)) past.push(entry);
      }
      syncHist();
      forgetHist(err, entry);
      if (!entry.left || unsure(err)) {
        var fault = replayFault(err, "Undo");
        if (done || run.n || entry.half) fault.message = "Undone in part. " + fault.message.replace("; nothing was changed.", ".");
        if (never(err) && !unsure(err) && past.length) fault.message += " Undo goes on with the change before it.";
        if (err && err.cancelled) histButtonsOn();
        showError(fault, tail, null, function (text, opts) {
          if (run.n || entry.half) opts.rest = entry;
          sayHist(text, opts);
        });
        return;
      }
      var why = err && err.cancelled ? "" : " " + replayFault(err, changeTo(steps[done])).message;
      sayHist((begun || run.n || entry.half ? "Undone in part." : "Undo not saved.") + why + tail, { error: true, rest: entry, actions: (err && err.signedOut ? [signInAction()] : []).concat(!entry.left.length ? [] : histButton("Undo the rest", function () {
        if (past[past.length - 1] === entry) undoLast(); else toast("Undo the changes made after it first.", { warn: true });
      })) });
    });
  }
  function redoLast() {
    if (histBusy || saving || bgBusy() || !future.length) return;
    var group = future[future.length - 1].group, parts = sameGroup(future, group);
    var gone = parts.reduce(function (n, entry) { return n + entry.changes.filter(function (ch) { return ch.action === "remove"; }).length; }, 0);
    var go = function (agreed) {
      if (histBusy || saving || bgBusy() || !future.length) return;
      histBusy = true;
      going("Redoing…");
      bulkSaid();
      grouped = { agreed: agreed };
      redoPart({ n: 0, unread: false, there: false, joined: [], stay: [] });
    };
    if (parts.length > 1 && gone) askRemoval(gone).then(function (yes) { if (yes) go(true); else histButtonsOn(); }); else go(false);
  }
  function askRemoval(n) {
    return new Promise(function (resolve) {
      var yes = false;
      ask({
        title: "Remove " + n + " different cards?", text: "They come out of the deck.", ok: "Remove " + n + " different cards", danger: true, cancel: "Keep them",
        onOk: function () { yes = true; resolve(true); }, onClose: function () { if (!yes) resolve(false); }
      });
    });
  }
  function redoPart(run) {
    var entry = future.pop();
    entry.undone = false;
    syncHist();
    var pairs = [];
    entry.changes.forEach(function (ch) {
      var fit = function (inv) {
        if (!inv.look) return inv.made === (ch.quantity || 1) ? 1 : 0;
        var finish = finishWord(ch.finish || (ch.foil === true ? "foil" : "Normal")), set = ch.set_code ? (ch.set_code + " " + ch.collector_number).toLowerCase() : "";
        return (inv.look.finish === finish ? 4 : 0) + (set && inv.look.set === set ? 2 : 0) + (inv.made === (ch.quantity || 1) ? 1 : 0);
      };
      if (ch.action === "add") entry.inverse.forEach(function (inv) {
        if (inv.action === "remove" && inv.relation_id && sameRow(inv, ch)) pairs.push({ ch: ch, inv: inv, fit: fit(inv) });
      });
    });
    pairs = pairs.sort(function (a, b) { return b.fit - a.fit; }).reduce(function (all, p) {
      return all.some(function (o) { return o.ch === p.ch || o.inv === p.inv; }) ? all : all.concat(p);
    }, []);
    var ownInverse = function (ch) { return pairs.filter(function (p) { return p.ch === ch; }).map(function (p) { return p.inv; })[0]; };
    replay(shifted(withWas(entry.changes, entry.inverse), function (ch) {
      var back = entry.inverse.filter(function (inv) { return inv.action === "set_quantity" && sameRow(inv, ch); })[0];
      return back ? back.quantity : 0;
    }).map(function (ch) {
      var made = ch.action === "add" && ownInverse(ch);
      var gone = ch.action === "remove" && entry.inverse.filter(function (inv) { return inv.action === "add" && inv.row && inv.row === ch.relation_id; })[0];
      return made ? Object.assign({}, ch, { row: made.relation_id }) : gone ? Object.assign({}, ch, { made: gone.quantity }) : ch;
    }), [], entry).then(function (d) {
      if (!entry.filed || d.there) return d;
      return replay(withWas(entry.filed.changes, entry.filed.inverse), [], entry).then(function () { return d; }, function (err) {
        d.stayed = err;
        entry.filed = null;
        return d;
      });
    }).then(function (d) {
      entry.inverse = asTaken(asAdded(entry.inverse, entry.changes, d.answer) || entry.inverse, d.answer);
      entry.after = entry.inverse.map(function (inv) { return countAfter(inv, entry.changes); });
      run.joined = run.joined.concat(d.joined);
      run.unread = run.unread || !d.read;
      run.there = run.there || d.there;
      run.stay = run.stay.concat(d.stay || []);
      if (run.joined.length) past = []; else if (!d.there) past.push(entry);
      if (!d.stayed && goesOn(future, entry.group)) { run.n++; redoPart(run); return; }
      sameGroup(past, entry.group).forEach(function (e) { e.half = false; });
      histBusy = false;
      going("");
      grouped = null;
      syncHist();
      if (d.stayed) {
        forgetHist();
        sayHist("Redone in part: the cards are added, but not moved to their category. " + replayFault(d.stayed, "Move").message, { error: true, actions: (past.length ? [histButton("Undo", undoLast)] : []).concat(historyLink()) });
        return;
      }
      replayed("Redone.", run.unread, run.joined, past.length ? "Undo" : "", undoLast, run.there, run.stay);
    }).catch(function (err) {
      histBusy = false;
      going("");
      grouped = null;
      var tail = joinedSaid(run.joined) || (unsure(err) && past.length ? OLDER : ""), fault = replayFault(err, "Redo");
      if (run.n && fault) fault.message = "Redone in part. " + fault.message.replace("; nothing was changed.", ".");
      if (elsewhere(err)) {
        var kept = run.n ? sameGroup(past, entry.group) : [], cut = past.length > kept.length;
        past = kept;
        future = sameGroup(future, entry.group);
        tail = joinedSaid(run.joined) + goesSaid(cut && !run.joined.length, entry, "Redo");
      } else if (unsure(err)) { past = []; future = []; } else if (!never(err)) future.push(entry);
      syncHist();
      forgetHist(err);
      if (err && err.cancelled) histButtonsOn();
      showError(fault, tail, null, sayHist);
    });
  }
  if (own && deckId) {
    document.addEventListener("keydown", function (ev) {
      if (!(ev.ctrlKey || ev.metaKey) || ev.altKey) return;
      var t = ev.target, tag = t && t.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (t && t.isContentEditable)) return;
      if (menu || document.documentElement.classList.contains("cardview-open") || $(".deck-toast[role=alertdialog], .edhplay-dialog, .printpick.open")) return;
      if (window.MtgBox && window.MtgBox.isOpen && window.MtgBox.isOpen()) return;
      var k = (ev.key || "").toLowerCase();
      if (k === "z" && !ev.shiftKey) { if (past.length) { ev.preventDefault(); undoLast(); } }
      else if ((k === "z" && ev.shiftKey) || (k === "y" && !ev.metaKey)) { if (future.length) { ev.preventDefault(); redoLast(); } }
    });
  }

  var refreshed = false;
  countHidden();
  if (own && deckId) finishSending();
  function alreadyText(d) { return "The deck showed " + d.already.join(", ") + " already, maybe from the first try, so that wasn't sent again; check the count."; }
  function applyAnswer(d, changes, undoChanges, replay, note, before, group) {
    var saved = note || "Saved. Snapshot kept under History.";
    var warns = (before || []).concat(d.warnings || []).filter(function (w, i, all) { return typeof w === "string" && w && all.indexOf(w) === i; });
    var how = warns.length ? { warn: true, sticky: true } : {};
    if (d.already && d.already.length) {
      saved += " " + alreadyText(d);
      how = { warn: true, sticky: true };
      undoChanges = null;
    }
    if (warns.length) saved += " " + warns.join(" ");
    var names = namesOf(changes);
    tally(changes);
    var uncounted = d.stale ? [] : changes.filter(function (ch) { return ch.action === "remove" && ch.seen === undefined; }).map(function (ch) { return { ch: ch, base: countBase(ch) }; });
    if (!replay) undoChanges = d.already && d.already.length ? null : asTaken(asAdded(undoChanges, changes, d), d);
    drawRows(d.rows, names, addsOf(changes), changes, d.new_rows);
    uncounted.forEach(function (u) { counted[countKey(u.ch)] = seenNow(u.ch) - u.base; });
    drawStats(d);
    if (menu && !menuCard.isConnected) closeMenu();
    var late = function (r) {
      drawRows(r.rows, names, addsOf(changes), changes, d.new_rows);
      drawStats(r);
      if (menu && !menuCard.isConnected) closeMenu();
    };
    if (replay) {
      if (d.stale) setTimeout(function () {
        lookAgain(function () { return readRows(names); }, late);
      }, 1500);
      return;
    }
    d.ended = record(changes, undoChanges, group);
    var mine = past[past.length - 1];
    if (saved.indexOf(OLDER) < 0) saved += d.ended;
    var actions = [];
    if (past.length) actions.push(histButton("Undo", undoLast));
    actions.push(historyLink());
    if (d.stale && !refreshed) {
      refreshed = true;
      toast("Saved. Refreshing…", { sticky: true, actions: actions });
      var from = saves, asked = undos, tell = function () {
        if (saves === from && undos === asked) { toast(saved, Object.assign({ actions: actions, entry: mine }, how)); return; }
        var there = toastEl && toastEl.isConnected ? $(".msg", toastEl).textContent : "";
        var undone = mine && mine.undone, stayed = /^Added \d+ cards?\. (.*?) ?Snapshot kept under History\./.exec(note || "");
        var left = (undone ? [] : [stayed && stayed[1], d.already && d.already.length ? alreadyText(d) : ""].concat(warns)).concat(saved.indexOf(OLDER) >= 0 ? OLDER.trim() : d.ended && d.ended.trim())
          .filter(function (w) { return w && there.indexOf(w) < 0; }).join(" ");
        if (!left) return;
        if (!there || unreadNow()) { toast(left, { warn: true, sticky: true, actions: [historyLink()] }); return; }
        clearTimeout(toastTimer);
        toastEl.classList.add("warn");
        $(".msg", toastEl).appendChild(document.createTextNode(" " + left));
      };
      var tellSoon = function (times) {
        if (times && (saving || histBusy || bgBusy() || customBusy())) idle().then(function () { setTimeout(function () { tellSoon(times - 1); }, 500); }); else tell();
      };
      setTimeout(function () {
        lookAgain(function () { return readRows(names).catch(function (err) { tellSoon(20); throw err; }); }, function (r) { late(r); tell(); }, 20, function () { tellSoon(20); });
      }, 1500);
      return;
    }
    toast(saved, Object.assign({ actions: actions, entry: mine }, how));
  }

  function changeFor(card, action, value) {
    var name = card.getAttribute("data-card");
    var zone = zoneOf(card);
    var ch = { action: action, card_name: name };
    if (zone === "side") ch.zone = "side";
    if (action === "set_quantity") ch.quantity = value;
    if (action === "set_category") ch.category = value;
    var rel = rowRel(card);
    if (rel) ch.relation_id = rel;
    return ch;
  }
  function catsAt(attrs) {
    var all = null;
    try { all = JSON.parse(attrs[1] || "null"); } catch (e) { all = null; }
    all = Array.isArray(all) ? all.filter(function (c) { return typeof c === "string" && c; }) : [];
    return all.length ? all : attrs[0] ? [attrs[0]] : [];
  }
  function savedOf(card) {
    var held = function (what) { var c = confirmedOf(card, what); return c && { is: c.state }; };
    var move = held("Move"), finish = held("Finish"), printing = held("Printing"), value = held("Mana value");
    var comp = held("Companion"), face = held("Show back face"), step = stepOf(card);
    var attrs = move ? move.is.spot.attrs : SPOT_ATTRS.map(function (a) { return card.getAttribute(a); });
    return {
      qty: step ? step.saved : qtyOf(card), zone: attrs[2] === "side" ? "side" : "main",
      cats: catsAt(attrs), stack: move ? move.is.cat : stackOf(card),
      set: String((printing ? printing.is.set : card.getAttribute("data-set")) || "").trim(),
      finish: finishWord((finish ? finish.is : printing ? printing.is.finish : card.getAttribute("data-finish")) || "Normal"),
      value: value ? value.is : card.getAttribute("data-mv"),
      companion: comp ? !!comp.is : card.hasAttribute("data-companion"), back_face: face ? !!face.is : card.hasAttribute("data-flipped"),
      label: card.getAttribute("data-label") || ""
    };
  }
  function rowRel(card) {
    var rel = Number(card.getAttribute("data-rel"));
    return rel > 0 && rel % 1 === 0 ? rel : null;
  }
  function twinIn(card, zone) {
    return savedRows(card.getAttribute("data-card"), zone).some(function (c) { return c !== card; });
  }
  function tagBack(ch, tag) {
    if (!tag.name && !isColoured(tag)) return;
    ch.label = tag.name;
    if (tag.colour) ch.color = tag.colour;
  }
  function rowBack(name, was, row) {
    var print = was.set.split(/\s+/), inv = { action: "add", card_name: name, quantity: was.qty, back: true };
    if (was.cats.length) inv.category = was.cats[0];
    if (was.cats.length > 1) inv.categories = was.cats;
    if (print.length === 2) { inv.set_code = print[0].toLowerCase(); inv.collector_number = print[1]; }
    if (was.finish !== "Normal") inv.finish = was.finish.toLowerCase();
    if (was.companion) inv.companion = true;
    if (was.back_face) inv.flipped_default = true;
    var tag = splitLabel(was.label);
    tagBack(inv, tag);
    if (/^\d+(\.\d+)?$/.test(was.value || "")) inv.mana_value = Number(was.value);
    inv.row = row;
    if (was.zone === "side") inv.zone = "side";
    return inv;
  }
  function without(o, key) { var out = Object.assign({}, o); delete out[key]; return out; }
  function asTaken(inverse, d) {
    var removed = d.removed;
    return inverse && inverse.map(function (inv) {
      var r = inv.action === "add" && inv.row && (removed || []).filter(function (o) { return Number(o.relation_id) === relNow(inv.row); })[0];
      if (inv.action !== "add" || !inv.back) return inv;
      var left = (d.rows ? sameFace(d.rows, inv.card_name).map(function (o) { return Number(o.relation_id); }) :
        ["main", "side"].reduce(function (all, zone) { return all.concat(savedRows(inv.card_name, zone).map(rowRel)); }, [])).filter(function (n) { return n > 0; });
      if (!r) return Object.assign(without(inv, "by"), { rows_left: left });
      return Object.assign(rowBack(inv.card_name, {
        qty: Math.max(1, r.qty + (inv.by || 0)), zone: r.zone, cats: r.categories || [], set: String(r.set_code || "") + " " + (r.collector_number || ""), finish: finishWord(r.finish || "Normal"),
        companion: r.companion, back_face: r.back_face, label: r.label || "", value: r.mana_value === null || r.mana_value === undefined ? "" : String(r.mana_value)
      }, inv.row), { rows_left: left });
    });
  }
  function inverseFor(card, ch) {
    var name = card.getAttribute("data-card"), was = savedOf(card), zone = was.zone, print = was.set.split(/\s+/);
    var inv = { action: ch.action, card_name: name };
    var alone = !!ch.relation_id || !twinIn(card, zone);
    if (ch.action === "set_quantity") inv.quantity = was.qty;
    else if (ch.action === "set_finish") { if (!alone) return null; inv.finish = was.finish.toLowerCase(); }
    else if (ch.action === "set_printing") {
      if (!alone || print.length !== 2) return null;
      inv.set_code = print[0].toLowerCase();
      inv.collector_number = print[1];
      if (ch.finish) inv.finish = was.finish.toLowerCase();
    } else if (ch.action === "set_mana_value") inv.mana_value = was.value === null || was.value === "" ? null : Number(was.value);
    else if (ch.action === "set_companion") inv.companion = was.companion;
    else if (ch.action === "set_back_face") inv.back_face = was.back_face;
    else if (ch.action === "set_label") {
      var had = splitLabel(was.label);
      inv.label = had.name;
      if (had.name ? had.colour : isColoured(had)) inv.color = had.colour;
      if (had.name || inv.color) inv.back = true;
    } else if (ch.action === "remove") {
      return [rowBack(name, was, Number(card.getAttribute("data-rel")))];
    } else if (ch.action === "set_category") {
      if (was.cats.length) inv.category = was.cats[0];
      else if (ch.relation_id) inv.back = true;
      else return null;
      if (was.cats.length > 1) inv.categories = was.cats;
      zone = excluded.indexOf(ch.category) >= 0 ? "side" : "main";
      if (!ch.relation_id && twinIn(card, zone)) return null;
    } else return null;
    if (zone === "side") inv.zone = "side";
    if (ch.relation_id) inv.relation_id = ch.relation_id;
    return [inv];
  }
  function confirmNotes(list, printing) {
    var seen = Object.create(null);
    var noted = list.filter(function (c) {
      var n = c.getAttribute("data-card");
      if (!c.getAttribute("data-notes") || seen[n]) return false;
      seen[n] = true;
      return true;
    });
    if (!noted.length) return Promise.resolve(true);
    return new Promise(function (resolve) {
      var one = noted.length === 1, answered = false;
      var told = function () { answered = true; noted.forEach(function (c) { notesTold[c.getAttribute("data-card")] = true; }); resolve(true); };
      var who = one ? "“" + noted[0].getAttribute("data-card") + "” has a card note" : noted.length + " of these cards have card notes";
      ask(printing ? {
        title: "Change the printing and lose the note?",
        text: who + " on Archidekt. Changing the printing deletes the note for good: Undo brings the old printing back without it (the gateway cannot write notes).",
        ok: "Change anyway", danger: true, cancel: "Keep it", focus: "cancel",
        onOk: told,
        onClose: function () { if (!answered) resolve(false); }
      } : {
        title: one ? "Remove the card and its note?" : "Remove the cards and their notes?",
        text: who + " on Archidekt. Removing deletes the note for good: Undo puts the card back without it (the gateway cannot write notes).",
        ok: "Remove anyway", danger: true, cancel: one ? "Keep it" : "Keep them", focus: "cancel",
        onOk: told,
        onClose: function () { if (!answered) resolve(false); }
      });
    });
  }
  function countSaying(card, n) { return "Saving " + card.getAttribute("data-card") + ": " + copies(n) + "…"; }
  function copies(n) { return n + (n === 1 ? "\u00a0copy" : "\u00a0copies"); }
  function expected(card) {
    var step = stepOf(card);
    return (step ? step.shown : qtyOf(card)) + adding(card);
  }
  function stepOf(card) { return qtySteps.filter(function (s) { return s.card === card; })[0] || null; }
  var MOST = 99;
  function stepQty(card, delta) {
    if (isCustom(card)) { customStep(card, delta); return; }
    var s = stepOf(card);
    var q = (s ? s.shown : qtyOf(card)) + delta;
    var more = adding(card);
    if (delta < 0 && q + more <= 0) { removeCard(card); return; }
    if (delta > 0 && q + more > MOST) return;
    if (!s) { s = { card: card, shown: q, saved: qtyOf(card), row: rowRel(card), timer: 0, queued: false, marks: [] }; qtySteps.push(s); }
    s.shown = q;
    setQty(card, Math.max(1, q));
    refreshStacks();
    savingNote(countSaying(card, Math.max(1, q + more)), false, card, "Quantity");
    s.asked = tick;
    s.marks.push(tick);
    syncHist();
    if (!s.queued) { clearTimeout(s.timer); s.timer = setTimeout(function () { sendSteps(s); }, 400); }
  }
  function rebase(s, qty) {
    var more = qty - (s.sending || s.saved);
    s.saved = qty;
    s.sending = 0;
    s.shown += more;
    setQty(s.card, Math.max(1, s.shown));
  }
  function flushSteps() { qtySteps.forEach(function (s) { if (s.timer) sendSteps(s); }); }
  function settleSteps(s) {
    if (s.timer || s.queued) return;
    var i = qtySteps.indexOf(s);
    if (i >= 0) qtySteps.splice(i, 1);
    syncHist();
  }
  function sendSteps(s) {
    clearTimeout(s.timer);
    s.timer = 0;
    s.queued = true;
    var card = s.card, name = card.getAttribute("data-card"), sent = 0;
    var job = {
      card: card, what: "Quantity", row: s.row,
      start: function () {
        s.queued = false;
        if (s.gone || s.shown === s.saved) { settleSteps(s); return null; }
        if (s.shown < 1 && adding(card)) { s.timer = setTimeout(function () { sendSteps(s); }, 400); return null; }
        sent = s.sending = s.shown;
        job.asked = s.asked;
        job.marks = s.marks.splice(0);
        job.by = sent - s.saved;
        return { changes: [changeFor(card, "set_quantity", sent)], saying: countSaying(card, sent) };
      },
      saved: function (d) {
        var row = d && d.rows && !d.stale ? rowOf(changeFor(card, "set_quantity", sent), d.rows) : null, has = row ? row.qty : sent;
        if (s.sending) s.shown += has - sent;
        s.saved = has;
        s.sending = 0;
        if (!s.gone) { setQty(card, Math.max(1, s.shown)); refreshStacks(); }
        settleSteps(s);
      },
      undo: function () {
        s.sending = 0;
        if (s.shown !== s.saved) { job.by = s.shown - s.saved; job.asked = s.asked; job.marks = job.marks.concat(s.marks.splice(0)); }
        s.shown = s.saved;
        if (!s.gone) { setQty(card, s.saved); refreshStacks(); }
        settleSteps(s);
        return name + " is back to " + copies(s.saved) + ".";
      }
    };
    background(job);
  }
  function removeCard(card) {
    if (isCustom(card)) { customRemove(card); return; }
    var name = card.getAttribute("data-card"), row = rowRel(card);
    confirmNotes([card]).then(function (yes) {
      if (!yes) return;
      var s = stepOf(card);
      if (s) { clearTimeout(s.timer); s.timer = 0; s.gone = true; }
      var filed = holdConfirmed(card, "Move", function () { return { spot: spotOf(card), cat: byCategory ? stackOf(card) : catOf(card) }; });
      var near = card.closest(".stack");
      var saying = "Removing " + name + "…", unsent = false;
      card.remove();
      leaving.push(card);
      refreshStacks();
      closeMenu();
      closeViewer();
      if (!document.activeElement || document.activeElement === document.body) focusNear(near);
      savingNote(saying, false, card, "Removal");
      background({
        card: card, what: "Removal", row: s ? s.row : row,
        start: function () {
          unsent = !!s && s.shown !== s.saved;
          var by = unsent ? s.shown - s.saved : 0;
          if (s) { setQty(card, s.saved); settleSteps(s); }
          return { changes: [changeFor(card, "remove")], saying: saying, by: by };
        },
        saved: function () { var st = filed.state.spot.stack; keepRemoved(card, st ? st.getAttribute("data-group") : ""); },
        undo: function () {
          putBack(card, filed.state.spot);
          var own = catsOf(card)[0] || sideCat;
          var where = zoneOf(card) !== "side" ? "the deck" : /^(maybeboard|sideboard)$/i.test(own) ? "the " + own : "“" + own + "”";
          return name + " is back in " + where + "." + (unsent ? " Your change of its copies before that was not sent." : "");
        },
        done: function () { leaving.splice(leaving.indexOf(card), 1); releaseConfirmed(filed); }
      });
    });
  }
  function moveTo(card, to, target) {
    if (isCustom(card)) { customMove(card, to, target); return; }
    var name = card.getAttribute("data-card");
    var from = byCategory ? stackOf(card) : catOf(card);
    var ch = changeFor(card, "set_category", to);
    noteTouch([cardOf(card)], "Move");
    var held = holdConfirmed(card, "Move", function () { return { spot: spotOf(card), cat: from }; }), gen = held.gen;
    held.queued++;
    var saying = "Moving " + name + " to " + to + "…";
    var zone = excluded.indexOf(to) >= 0 ? "side" : "main";
    card.setAttribute("data-cat", to);
    card.removeAttribute("data-allcats");
    card.setAttribute("data-zone", zone);
    card.classList.toggle("side", zone === "side" && card.classList.contains("row"));
    target = target || (byCategory ? ensureStack(to) : null);
    var focused = document.activeElement === card;
    if (target) $(".cards, .rows", target).appendChild(card);
    if (focused) card.focus();
    refreshStacks();
    var now = { spot: spotOf(card), cat: to };
    savingNote(saying, false, card, "Move");
    background({
      card: card, what: "Move",
      chain: held, to: now, plan: { changes: [ch], saying: saying },
      start: function () { return held.gen === gen ? this.plan : null; },
      saved: function () { held.state = now; },
      undo: function () {
        held.gen++;
        var back = held.state;
        putBack(card, back.spot, !card.isConnected);
        return name + " is back in " + (back.cat || "its category") + "." +
          droppedNote(held, "Your later move of it was not sent.", "Your later moves of it were not sent.");
      },
      done: function () { held.queued--; releaseConfirmed(held); }
    });
  }
  function catsShown(card) {
    var own = catsOf(card);
    return own.length ? own : [byCategory && stackOf(card) || typeCategory(card.getAttribute("data-type"))];
  }
  function catsToLock(card) {
    if (byCategory || catsOf(card).length || isCustom(card)) return Promise.resolve(catsShown(card));
    return Fetch.tries(function () {
      return api(editUrl, { refresh: true, names: [card.getAttribute("data-card")], view: viewNow(), group: "category", sort: sortNow() });
    }).then(function (d) {
      if (!d.ok || !d.rows) throw new Error(d.message || "The deck could not be read.");
      var row = d.rows.filter(function (r) { return r.relation_id === rowRel(card); })[0] || sameFace(d.rows, card.getAttribute("data-card"))[0];
      return row && row.stack ? [row.stack] : catsShown(card);
    });
  }
  function categoryChoices(card) {
    var cur = catsShown(card)[0];
    var names = deckCats.slice();
    if (byCategory) $$(".stack", cards).forEach(function (st) { var n = st.getAttribute("data-group"); if (names.indexOf(n) < 0) names.push(n); });
    if (names.indexOf(sideCat) < 0) names.push(sideCat);
    return names.map(function (n) { return { name: n, current: n === cur, side: excluded.indexOf(n) >= 0 }; });
  }

  function showPrinting(card, pr) {
    var oldImg = card.getAttribute("data-img") || "";
    if (pr.set) {
      card.setAttribute("data-set", pr.set);
      $$(".set", card).forEach(function (s) {
        s.textContent = s.textContent.indexOf(" ") >= 0 ? printLabel(pr.set) : pr.set.split(" ")[0];
        s.title = printLabel(pr.set);
      });
    }
    if (pr.img && pr.img !== oldImg) {
      card.setAttribute("data-img", pr.img);
      if (oldImg) $$("img", card).forEach(function (i) { if (i.getAttribute("src") === oldImg) i.src = pr.img; });
    }
    if (pr.price !== undefined) {
      var p = pr.price === null || isNaN(pr.price) ? null : Number(pr.price);
      if (p === null) card.removeAttribute("data-price"); else card.setAttribute("data-price", p.toFixed(2));
      var cell = $(".price", card);
      if (cell) cell.textContent = p === null ? "" : money(p);
    }
    if (pr.finish) setFinish(card, pr.finish);
  }
  function printingOf(card) {
    var price = parseFloat(card.getAttribute("data-price"));
    return { set: card.getAttribute("data-set") || "", img: card.getAttribute("data-img") || "",
      price: isNaN(price) ? null : price, finish: card.getAttribute("data-finish") || "Normal" };
  }
  function changePrinting(card) {
    var Pick = window.MtgPrintPick;
    if (!Pick || !card.isConnected) return;
    var pr = (card.getAttribute("data-set") || "").trim().split(/\s+/);
    Pick.open({
      name: card.getAttribute("data-card") || "",
      current: pr.length === 2 && pr[0] ? { set: pr[0].toLowerCase(), number: pr[1] } : null,
      finish: card.getAttribute("data-finish") || "Normal",
      returnFocus: card,
      deck: true,
      onPick: function (p, info) { if (card.isConnected) savePrinting(card, p, info); }
    });
  }
  function scryFinishOf(card) {
    var f = (card.getAttribute("data-finish") || "").toLowerCase();
    return f === "foil" || f === "etched" ? f : "nonfoil";
  }
  function watchCard(card, printing, finish) {
    var name = card.getAttribute("data-card") || "";
    var body = { name: name, finish: finish || scryFinishOf(card) };
    if (printing) { body.set_code = printing.set; body.collector_number = printing.collector_number; }
    var CardMenu = window.MtgCardMenu, was = !!(CardMenu && CardMenu.isWatched(name));
    return api("/watchlist/api/watch", body).then(function (d) {
      if (!d.ok) { toast(d.message || "The card could not be watched.", { error: true }); throw new Error("refused"); }
      var w = d.watch || {};
      if (CardMenu) CardMenu.markWatched(w.name || name, true);
      var open = el("a", "btn", "Open the watchlist");
      open.href = "/watchlist?q=" + enc(w.name || name);
      if (!w.created) { toast(d.message || (w.name || name) + " is on your watchlist.", { actions: [open] }); return w; }
      var undo = el("button", "btn", "Undo");
      undo.type = "button";
      undo.addEventListener("click", function () {
        undo.disabled = true;
        api("/watchlist/api/unwatch", { watch_id: w.watch_id }).then(function (u) {
          if (!u.ok && u.status !== 404) { toast(u.message || "The watch could not be undone.", { error: true }); return; }
          if (CardMenu && !was) CardMenu.markWatched(w.name || name, false);
          toast((w.name || name) + " is no longer on your watchlist.");
        }).catch(function (err) { toast(Fetch.problem(err, "the card is still watched").text, { error: true }); });
      });
      toast(d.message || (w.name || name) + " added to your watchlist.", { actions: [open, undo] });
      return w;
    }, function (err) { toast(Fetch.problem(err, "the card was not watched").text, { error: true }); throw err; });
  }
  function artVariants(card) {
    var Pick = window.MtgPrintPick;
    if (!Pick || !card.isConnected) return;
    var pr = (card.getAttribute("data-set") || "").trim().split(/\s+/);
    var opts = {
      name: card.getAttribute("data-card") || "",
      current: pr.length === 2 && pr[0] ? { set: pr[0].toLowerCase(), number: pr[1] } : null,
      finish: card.getAttribute("data-finish") || "Normal",
      returnFocus: card,
      deck: true,
      onWatch: function (p, finish) { return watchCard(card, p, finish); }
    };
    if (own && deckId) opts.onPick = function (p, info) { if (card.isConnected) savePrinting(card, p, info); };
    Pick.open(opts);
  }
  var FINISH_WORDS = { normal: "Normal", foil: "Foil", etched: "Etched" };
  function printLabel(set) { return String(set || "").trim().replace(/\s+/, " #"); }
  function savePrinting(card, p, info) {
    if (info.onlyFinish) { setFinishOf(card, info.finish.charAt(0).toUpperCase() + info.finish.slice(1)); return; }
    confirmNotes([card], true).then(function (yes) { if (yes && card.isConnected) sendPrinting(card, p, info); });
  }
  function sendPrinting(card, p, info) {
    var name = card.getAttribute("data-card") || "";
    var was = printingOf(card);
    var label = String(p.set).toUpperCase() + " " + p.collector_number;
    var said = printLabel(label);
    var ch = { action: "set_printing", card_name: name, set_code: String(p.set).toLowerCase(), collector_number: String(p.collector_number) };
    if (info.changed) ch.finish = info.finish;
    var zone = zoneOf(card), rel = rowRel(card);
    if (zone === "side") ch.zone = "side";
    if (rel) ch.relation_id = rel;
    var fin = info.finish.charAt(0).toUpperCase() + info.finish.slice(1);
    var now = { set: label, img: p.image_normal || p.image_small || "", price: window.MtgPrintPick.priceOf(p, info.finish), finish: fin };
    var held = holdConfirmed(card, "Printing", function () { return was; }), gen = held.gen;
    var before = held.queued ? held.last : null, finish = info.changed || (before && before.finish) ? info.finish : "";
    held.queued++;
    var saying = "Changing " + name + " to " + said + "…";
    showPrinting(card, now);
    refreshStacks();
    savingNote(saying, false, card, "Printing");
    var note = "Saved. " + name + " is now " + said +
      (info.changed && info.chosen ? ", " + FINISH_WORDS[info.finish] : "") +
      (info.changed && !info.chosen ? ", " + FINISH_WORDS[info.finish] + ": that printing is not made in " + FINISH_WORDS[info.from] : "") +
      ". Snapshot kept under History.";
    background({
      card: card, what: "Printing",
      chain: held, to: now, finish: finish, plan: { changes: [ch], saying: saying, note: note },
      start: function () { return held.gen === gen ? this.plan : null; },
      saved: function () {
        var finish = confirmedOf(card, "Finish");
        held.state = ch.finish ? now : Object.assign({}, now, { finish: held.state.finish });
        if (finish) finish.state = held.state.finish;
      },
      undo: function () {
        held.gen++;
        var back = held.state, finish = confirmedOf(card, "Finish");
        if (finish) finish.state = back.finish;
        showPrinting(card, finish ? Object.assign({}, back, { finish: "" }) : back);
        refreshStacks();
        return name + " is back to " + printLabel(back.set) + "." +
          droppedNote(held, "Your later printing change was not sent.", "Your later printing changes were not sent.");
      },
      done: function () { held.queued--; releaseConfirmed(held); }
    });
  }

  var CardView = window.MtgCardView;
  function closeViewer() { if (CardView) CardView.close(); }
  function openViewer(card) {
    if (!CardView) return;
    var name = card.getAttribute("data-card") || "";
    var data = CardView.fromElement(card);
    var prints = openPrintings(card);
    if (prints) data.onPrintings = prints;
    var acts = [];
    if (own && deckId) {
      var ctl = el("span", "qtyctl");
      ctl.setAttribute("role", "group");
      ctl.setAttribute("aria-label", "Copies in the deck");
      var minus = el("button", "btn", "−");
      minus.type = "button";
      var n = el("b", "n", String(qtyOf(card)));
      n.setAttribute("aria-live", "polite");
      var plus = el("button", "btn", "+");
      plus.type = "button";
      var relabel = function () {
        var q = qtyOf(card);
        n.textContent = String(q);
        minus.setAttribute("aria-label", expected(card) <= 1 ? "Remove the last copy" : "One fewer: " + (expected(card) - 1));
        labelPlus(plus, card, "One more");
      };
      relabel();
      qtyLabels.push({ el: n, card: card, show: relabel });
      minus.addEventListener("click", function () { stepQty(card, -1); });
      plus.addEventListener("click", function () { stepQty(card, 1); });
      var steps = el("span", "ui-step");
      steps.appendChild(minus); steps.appendChild(n); steps.appendChild(plus);
      ctl.appendChild(steps);
      acts.push(ctl);
      var move = el("button", "btn", "Move to…");
      move.type = "button";
      move.addEventListener("click", function () {
        closeViewer();
        setTimeout(function () { var r = card.getBoundingClientRect(); openMenu(card, r.left + r.width / 2, r.top + r.height / 2, { submenu: true }); }, 50);
      });
      acts.push(move);
      var rm = el("button", "btn btn-outline-danger", removeLabel(card));
      rm.type = "button";
      rm.addEventListener("click", function () { removeCard(card); });
      acts.push(rm);
      if (!isCustom(card)) {
        acts.push(el("span", "br"));
        var ownBtn = binderButton(name);
        acts.push(ownBtn);
      }
      CardView.open(data, acts);
      if (ownBtn && binderLost[name]) binderSaid(ownBtn, name, { lost: true });
      return;
    }
    if (isCustom(card)) { CardView.open(data, acts); return; }
    var binderBtn = binderButton(name);
    acts.push(binderBtn);
    CardView.open(data, acts);
    if (binderLost[name]) binderSaid(binderBtn, name, { lost: true });
  }
  var binderLost = Object.create(null);
  function binderButton(name) {
    var btn = el("button", "btn", "Add to binder");
    btn.type = "button";
    btn.addEventListener("click", function () { addToBinder(btn, name); });
    return btn;
  }
  function binderSaid(btn, name, d) {
    btn.textContent = "Add to binder";
    btn.disabled = !!d.lost;
    var said = el("p", "notice error");
    said.id = "binder-said";
    said.setAttribute("role", "alert");
    said.appendChild(el("span", "msg", d.lost ? "It is not known whether " + name + " was added." : "Adding " + name + " to your binder: " + Fetch.problem(d, "the card was not added").text));
    var next = d.signedOut ? signInAction() : d.lost ? el("a", "btn", "Open binder") : null;
    if (d.lost) next.href = "/collection?q=" + enc(name);
    if (next) {
      said.style.cssText = "display:flex;flex-wrap:wrap;gap:.5rem .75rem";
      said.firstChild.style.flex = "1 1 100%";
      next.style.marginLeft = "auto";
      said.appendChild(next);
    }
    if (d.lost) btn.setAttribute("aria-describedby", said.id);
    btn.mtgSaid = said;
    if (btn.parentNode) btn.parentNode.insertAdjacentElement("afterend", said);
  }
  function addToBinder(btn, name) {
    var old = btn.nextSibling;
    if (old && old.classList && old.classList.contains("addfailed")) old.remove();
    btn.disabled = true;
    btn.textContent = "Adding…";
    if (btn.mtgSaid) { btn.mtgSaid.remove(); btn.mtgSaid = null; }
    Fetch.answer("/collection/api/add", {
      body: JSON.stringify({ items: [{ name: name, quantity: 1 }], source: "manual" }), csrf: CSRF, what: "the card was not added"
    }).then(function (d) {
      if (d.ok && d.added && d.added.length) { btn.textContent = "Added to your binder"; return; }
      if (d.lost) binderLost[name] = true;
      binderSaid(btn, name, d);
    });
  }
  function scryfallLink(name, cls) {
    var scry = el("a", cls || "btn", "Open on Scryfall");
    scry.href = "https://scryfall.com/search?q=" + encodeURIComponent("!\"" + name + "\"");
    scry.target = "_blank";
    scry.rel = "noopener noreferrer";
    return scry;
  }

  var menu = null, menuCard = null, menuStack = null, menuFocusBack = false;
  var menuScrim = null;
  var Layers = window.MtgLayers, menuLayer = null;
  function closeMenu(fromBack) {
    if (!menu) return;
    var m = menu, card = menuCard, stack = menuStack, back = menuFocusBack, layer = menuLayer;
    menu = null; menuCard = null; menuStack = null; menuFocusBack = false; menuLayer = null;
    m.remove();
    if (menuScrim) { menuScrim.remove(); menuScrim = null; }
    if (layer && !fromBack && Layers) {
      scrollGrace = Date.now() + 400;
      Layers.release(layer);
    }
    flushSteps();
    if (!back) return;
    if (card && card.isConnected) { card.focus(); return; }
    focusNear(stack);
  }
  window.MtgDeckCardMenu = { backPending: function () { return !!(Layers && Layers.backPending()); } };
  function menuItem(text, ic, onClick, cls) {
    var b = el("button", cls || "", "");
    b.type = "button";
    b.setAttribute("role", "menuitem");
    b.appendChild(ic ? icon(ic) : iconSlot());
    b.appendChild(document.createTextNode(text));
    if (onClick) b.addEventListener("click", function (e) { stop(e); onClick(); });
    return b;
  }
  function switchItem(b, on) {
    if (on) {
      var t = icon("check");
      if (t.classList) t.classList.add("on-mark");
      b.appendChild(t);
    }
    return b;
  }
  function iconSlot() {
    var s = el("span", "ic-slot");
    s.setAttribute("aria-hidden", "true");
    return s;
  }
  function icon(name) {
    var tpl = $("template.icons", cards);
    var src = tpl ? tpl.content.querySelector("[data-ic='" + name + "'] svg") : null;
    return src ? src.cloneNode(true) : iconSlot();
  }
  function chevron() {
    var arrow = window.MtgMenu.icon("chev");
    arrow.classList.add("chev");
    return arrow;
  }
  function groupHead(text) { return el("div", "ghead", text); }
  function appendGroup(m, name, nodes, fold) {
    if (!nodes.length) return;
    if (!fold) {
      m.appendChild(groupHead(name));
      nodes.forEach(function (n) { m.appendChild(n); });
      return;
    }
    var btn = el("button", "ghead fold", "");
    btn.type = "button";
    btn.setAttribute("role", "menuitem");
    btn.setAttribute("aria-haspopup", "true");
    btn.setAttribute("aria-expanded", "false");
    btn.appendChild(icon("more"));
    btn.appendChild(document.createTextNode(name));
    btn.appendChild(chevron());
    var grp = el("div", "grp");
    grp.setAttribute("role", "group");
    grp.setAttribute("aria-label", name);
    grp.hidden = true;
    nodes.forEach(function (n) { grp.appendChild(n); });
    btn.addEventListener("click", function (e) {
      stop(e);
      var open = grp.hidden;
      grp.hidden = !open;
      btn.setAttribute("aria-expanded", open ? "true" : "false");
      if (!open) { menuEnds(m); return; }
      fit(m);
      showOpened(m, btn, grp);
      var f = $("[role=menuitem]:not([disabled]), [role=menuitemcheckbox]:not([disabled])", grp);
      if (f) f.focus({ preventScroll: true });
    });
    btn.addEventListener("keydown", function (e) { if (e.key === "ArrowRight" && grp.hidden) { stop(e); btn.click(); } });
    m.appendChild(btn);
    m.appendChild(grp);
  }
  function narrow() { return window.matchMedia("(max-width: 599.98px)").matches; }
  function labelPlus(plus, card, more) {
    var full = expected(card) >= MOST;
    plus.setAttribute("aria-label", more + ": " + (full ? "at most " + copies(MOST) : Math.max(1, expected(card) + 1)));
    plus.classList.toggle("off", full);
    if (full) { plus.setAttribute("aria-disabled", "true"); plus.title = "At most " + copies(MOST); }
    else { plus.removeAttribute("aria-disabled"); plus.removeAttribute("title"); }
  }
  function menuHead(m, card, name, step) {
    var top = el("div", "headrow");
    var head = el("div", "head");
    head.appendChild(el("span", "nm", name));
    top.appendChild(head);
    if (step) {
      var row = el("div", "qtyrow");
      row.setAttribute("role", "group");
      row.setAttribute("aria-label", "Copies of " + name + " in the deck");
      var minus = el("button", "step", "−");
      minus.type = "button";
      var n = el("b", "n", String(qtyOf(card)));
      var plus = el("button", "step", "+");
      plus.type = "button";
      var relabel = function () {
        var q = qtyOf(card);
        n.textContent = String(q);
        minus.setAttribute("aria-label", expected(card) <= 1 ? "Remove the last copy of " + name : "One fewer " + name + ": " + (expected(card) - 1));
        labelPlus(plus, card, "One more " + name);
      };
      relabel();
      qtyLabels.push({ el: n, card: card, show: relabel });
      minus.addEventListener("click", function (e) { stop(e); step(card, -1); });
      plus.addEventListener("click", function (e) { stop(e); step(card, 1); });
      row.appendChild(minus); row.appendChild(n); row.appendChild(plus);
      top.appendChild(row);
    }
    m.appendChild(top);
  }
  function moveToItems(m, card, mover) {
    var moveBtn = menuItem("Move to", "swap", null, "more");
    moveBtn.setAttribute("aria-haspopup", "true");
    moveBtn.setAttribute("aria-expanded", "false");
    moveBtn.appendChild(chevron());
    var sub = el("div", "sub");
    sub.setAttribute("role", "group");
    sub.setAttribute("aria-label", "Categories");
    sub.hidden = true;
    categoryChoices(card).forEach(function (c) {
      var b = menuItem(c.name, c.current ? "check" : c.side ? "eye-off" : "tag", function () { closeMenu(); mover(card, c.name); }, c.current ? "on" : "");
      if (c.side) b.title = "Not counted in the deck";
      if (c.current) { b.disabled = true; b.setAttribute("aria-current", "true"); }
      sub.appendChild(b);
    });
    if (window.MtgBox) {
      sub.appendChild(menuItem("New category…", "plus", function () {
        closeMenu();
        newCategoryBox(card, mover);
      }));
    }
    var toggleSub = function (open) {
      sub.hidden = !open;
      moveBtn.setAttribute("aria-expanded", open ? "true" : "false");
      if (!open) { menuEnds(m); return; }
      fit(m);
      showOpened(m, moveBtn, sub);
      var f = $("button:not([disabled])", sub);
      if (f) f.focus({ preventScroll: true });
    };
    moveBtn.addEventListener("click", function (e) { stop(e); toggleSub(sub.hidden); });
    moveBtn.addEventListener("keydown", function (e) { if (e.key === "ArrowRight") { stop(e); toggleSub(true); } });
    sub.addEventListener("keydown", function (e) { if (e.key === "ArrowLeft") { stop(e); toggleSub(false); moveBtn.focus(); } });
    m.appendChild(moveBtn);
    m.appendChild(sub);
  }
  function newCategoryBox(card, mover) {
    var Box = window.MtgBox;
    var form = el("form", "catform");
    var input = el("input");
    input.type = "text"; input.id = "movecat-name"; input.maxLength = 60; input.autocomplete = "off";
    input.required = true;
    input.placeholder = "e.g. Removal"; input.setAttribute("data-ph", "Removal");
    form.appendChild(boxField("Category name", input));
    var ok = Box.button("Move here", "primary", null, { icon: "swap" });
    ok.type = "submit";
    ok.setAttribute("form", "movecat-form");
    form.id = "movecat-form";
    var cancel = Box.button("Cancel", "btn", null, { cancel: true });
    var name = card.getAttribute("data-card") || "the card";
    var box = Box.open({ title: "Move " + name + " to a new category", body: form, actions: [cancel, ok], returnFocus: card });
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var v = (input.value || "").trim().slice(0, 60);
      if (!v) { box.fieldError(input, "Give the category a name."); return; }
      box.close();
      mover(card, v);
    });
  }
  function finishItems(card) {
    var frag = document.createDocumentFragment();
    var m = menu;
    var finBtn = menuItem("Finish", "layers", null, "finbtn");
    finBtn.setAttribute("aria-haspopup", "true");
    finBtn.setAttribute("aria-expanded", "false");
    finBtn.appendChild(chevron());
    var finSub = el("div", "finsub");
    finSub.setAttribute("role", "group");
    finSub.setAttribute("aria-label", "Finishes");
    finSub.hidden = true;
    var curFin = finishOf(card);
    FINISH_CHOICES.forEach(function (f) {
      var b = menuItem(f, f === curFin ? "check" : "", function () { setFinishOf(card, f); }, f === curFin ? "on" : "");
      if (f === curFin) { b.disabled = true; b.setAttribute("aria-current", "true"); }
      finSub.appendChild(b);
    });
    var toggleFin = function (open) {
      finSub.hidden = !open;
      finBtn.setAttribute("aria-expanded", open ? "true" : "false");
      if (!open) { menuEnds(m); return; }
      fit(m);
      showOpened(m, finBtn, finSub);
      var f = $("button:not([disabled])", finSub);
      if (f) f.focus({ preventScroll: true });
    };
    finBtn.addEventListener("click", function (e) { stop(e); toggleFin(finSub.hidden); });
    finBtn.addEventListener("keydown", function (e) { if (e.key === "ArrowRight") { stop(e); toggleFin(true); } });
    finSub.addEventListener("keydown", function (e) { if (e.key === "ArrowLeft") { stop(e); toggleFin(false); finBtn.focus(); } });
    frag.appendChild(finBtn);
    frag.appendChild(finSub);
    return frag;
  }
  function openPrintings(card) {
    if (!window.MtgPrintPick) return null;
    if (document.body.hasAttribute("data-watchlist")) return function () { artVariants(card); };
    if (own && deckId) return function () { changePrinting(card); };
    return null;
  }
  function menuLink(text, ic, href) {
    var a = el("a", "", "");
    a.setAttribute("role", "menuitem");
    a.href = href;
    a.appendChild(icon(ic));
    a.appendChild(document.createTextNode(text));
    return a;
  }
  function reportItem(card, name) {
    if (!window.MtgDeckExtras || !document.getElementById("reportcard") || (own && isCustom(card))) return null;
    return menuItem("Report card…", "flag", function () { closeMenu(); window.MtgDeckExtras.open("reportcard", { card: name, custom: isCustom(card) }); });
  }
  function openMenu(card, x, y, opts) {
    opts = opts || {};
    closeMenu();
    var name = card.getAttribute("data-card") || "";
    var m = el("div", "menu ctxmenu");
    m.setAttribute("role", "menu");
    m.setAttribute("aria-label", "Card: " + name);
    var sheet = narrow();
    if (sheet) m.classList.add("cs-menu");
    menu = m;
    var Shared = window.MtgMenu, CardMenu = window.MtgCardMenu;
    var edits = own && deckId;
    if (isCustom(card)) {
      customItems(m, card, name);
      var rep = reportItem(card, name);
      if (rep) m.appendChild(rep);
    } else {
      menuHead(m, card, name, edits ? stepQty : null);
      m.appendChild(menuItem("Open card", "eye", function () { closeMenu(); openViewer(card); }));
      var prints = openPrintings(card);
      if (prints) m.appendChild(menuItem("Printings…", "image", function () { closeMenu(); prints(); }));
      if (edits) {
        moveToItems(m, card, moveTo);
        if (window.MtgDeckTag) m.appendChild(menuItem("Color tag…", "tag", function () { closeMenu(); window.MtgDeckTag(card); }));
      }
      var elsewhere = [];
      if (document.body.hasAttribute("data-watchlist")) {
        if (CardMenu && CardMenu.isWatched(name)) {
          elsewhere.push(menuLink("On your watchlist", "check", "/watchlist?q=" + enc(name)));
        } else {
          elsewhere.push(menuItem("Watch this card", "bookmark", function () { closeMenu(); watchCard(card, null).catch(function () {  }); }));
        }
      }
      if (Shared) elsewhere.push(menuItem("Add to binder", "collection", function () { closeMenu(); Shared.collect(name); }));
      if (Shared && Shared.pin) elsewhere.push(menuItem("Pin card", "pin", function () { closeMenu(); Shared.pin(name); }));
      elsewhere.push(menuLink(edits ? "Add to another deck…" : "Add to deck…", "plus", "/cards?q=" + enc(name)));
      appendGroup(m, "Elsewhere", elsewhere, false);
      var more = [];
      if (edits) {
        more.push(menuItem("Mana value…", "edit", function () { closeMenu(); manaValueForm(card); }));
        var comp = switchItem(menuItem("Companion", "user", function () { switchRow(card, "companion"); }, card.hasAttribute("data-companion") ? "on" : ""), card.hasAttribute("data-companion"));
        comp.setAttribute("role", "menuitemcheckbox");
        comp.setAttribute("aria-checked", card.hasAttribute("data-companion") ? "true" : "false");
        more.push(comp);
        if (name.indexOf("//") >= 0) {
          var back = switchItem(menuItem("Show back face", "swap", function () { switchRow(card, "back_face"); }, card.hasAttribute("data-flipped") ? "on" : ""), card.hasAttribute("data-flipped"));
          back.setAttribute("role", "menuitemcheckbox");
          back.setAttribute("aria-checked", card.hasAttribute("data-flipped") ? "true" : "false");
          more.push(back);
        }
        if (zoneOf(card) === "main") more.push(finishItems(card));
        if (window.MtgDeckExtras && document.getElementById("lock")) {
          more.push(menuItem("Lock categories", "lock", function () {
            closeMenu();
            window.MtgDeckExtras.open("lock", { card: name, cats: catsToLock(card) });
          }));
        }
      }
      if (Shared) more.push(menuItem("Copy name", "copy", function () { closeMenu(); Shared.copyAndSay(name, "Name copied."); }));
      var scry = scryfallLink(name, "");
      scry.setAttribute("role", "menuitem");
      scry.insertBefore(icon("external"), scry.firstChild);
      more.push(scry);
      var report = reportItem(card, name);
      if (report) more.push(report);
      appendGroup(m, "More", more, narrow());
      if (edits) {
        m.appendChild(el("div", "sep"));
        m.appendChild(menuItem(removeLabel(card), "x", function () { removeCard(card); }, "danger"));
      }
    }
    m.addEventListener("keydown", function (e) {
      var items = $$(".qtyrow .step:not([disabled]), [role=menuitem]:not([disabled]), [role=menuitemcheckbox]:not([disabled])", m).filter(function (b) { return b.offsetParent !== null; });
      var i = items.indexOf(document.activeElement);
      if (e.key === "Escape") { stop(e); closeMenu(); return; }
      if (e.key === "ArrowDown") { stop(e); (items[i + 1] || items[0]).focus(); }
      else if (e.key === "ArrowUp") { stop(e); (items[i - 1] || items[items.length - 1]).focus(); }
      else if (e.key === "Home") { stop(e); items[0].focus(); }
      else if (e.key === "End") { stop(e); items[items.length - 1].focus(); }
      else if (e.key === "Tab") { closeMenu(); }
    });
    m.addEventListener("contextmenu", function (e) { e.preventDefault(); });
    menu = m;
    menuCard = card;
    menuStack = card.closest(".stack");
    menuFocusBack = true;
    menuScroll = [window.scrollX, window.scrollY];
    m.style.visibility = "hidden";
    if (sheet) {
      menuScrim = el("div", "cs-scrim");
      document.body.appendChild(menuScrim);
    }
    document.body.appendChild(m);
    m.style.left = x + "px";
    m.style.top = y + "px";
    fit(m);
    m.style.visibility = "";
    if (opts.submenu && own) { var mb = $(".more", m); if (mb) mb.click(); }
    var first = $("[role=menuitem]:not([disabled]):not(.step)", m);
    if (first && !(opts.submenu && own)) first.focus();
    if (Layers) menuLayer = Layers.open({ name: "menu", close: function () { if (menu === m) closeMenu(true); } });
  }
  function menuEnds(m) {
    if (!m.markEdges) m.markEdges = window.MtgLayers.edges(m);
    m.markEdges();
  }
  function showOpened(m, btn, part) {
    var end = part.offsetTop + part.offsetHeight - m.clientHeight;
    if (m.scrollTop < end) m.scrollTop = Math.min(btn.offsetTop, end);
    menuEnds(m);
  }
  function fit(m) {
    if (m.classList.contains("cs-menu")) { menuEnds(m); return; }
    var pad = 8;
    var x = parseFloat(m.style.left) || 0, y = parseFloat(m.style.top) || 0;
    m.style.maxHeight = "";
    m.style.left = "0px";
    var w = m.offsetWidth, h = m.offsetHeight;
    if (x + w + pad > window.innerWidth) x = Math.max(pad, window.innerWidth - w - pad);
    if (y + h + pad > window.innerHeight) y = Math.max(pad, window.innerHeight - h - pad);
    m.style.left = x + "px";
    m.style.top = y + "px";
    m.style.maxHeight = (window.innerHeight - y - pad) + "px";
    menuEnds(m);
  }
  cards.addEventListener("contextmenu", function (e) {
    var card = e.target.closest(".c, .row");
    if (!card || !cards.contains(card)) return;
    e.preventDefault();
    clearStaleDrag();
    if (picking || (menu && menuCard === card)) return;
    if (armed === card || touchCard) return;
    openMenu(card, e.clientX, e.clientY);
  });
  cards.addEventListener("keydown", function (e) {
    var card = e.target.closest(".c, .row");
    if (!card) return;
    if (e.key === "ContextMenu" || (e.shiftKey && e.key === "F10")) {
      stop(e);
      if (picking) return;
      var r = card.getBoundingClientRect();
      openMenu(card, r.left + Math.min(r.width / 2, 40), r.top + Math.min(r.height / 2, 40));
    }
  });
  document.addEventListener("pointerdown", function (e) {
    if (menu && !menu.contains(e.target) && !e.target.closest(".deck-toast")) closeMenu();
  }, true);
  document.addEventListener("keydown", function (e) { if (menu && e.key === "Escape" && !menu.contains(e.target)) { closeMenu(); } });
  var menuScroll = [0, 0], scrollGrace = 0;
  window.addEventListener("scroll", function (e) {
    if (!menu || (e.target instanceof Element && menu.contains(e.target))) return;
    if (Date.now() < scrollGrace) { menuScroll = [window.scrollX, window.scrollY]; return; }
    if (Math.abs(window.scrollX - menuScroll[0]) > 4 || Math.abs(window.scrollY - menuScroll[1]) > 4) closeMenu();
  }, { capture: true, passive: true });
  window.addEventListener("resize", function () { if (menu) closeMenu(); });

  var isStacks = cards.classList.contains("stacks");
  var dragged = null;
  var swallowClick = false;
  function clearStaleDrag() {
    if (!dragged || dragged !== nativeDrag) return;
    dragged.classList.remove("dragging");
    cards.classList.remove("carddrag");
    $$(".stack.dropping", cards).forEach(function (s) { s.classList.remove("dropping"); });
    dragged = null; nativeDrag = null;
  }
  var nativeDrag = null;
  cards.addEventListener("click", function (e) {
    var card = e.target.closest(".c, .row");
    if (!card || !cards.contains(card) || dragged || swallowClick) return;
    if (picking) { e.preventDefault(); togglePick(card); return; }
    var fan = card.closest(".cards");
    if (isStacks && touch && fan && !fan.classList.contains("fanned")) {
      $$(".cards.fanned", cards).forEach(function (f) { f.classList.remove("fanned"); });
      fan.classList.add("fanned");
      return;
    }
    openViewer(card);
  });
  cards.addEventListener("keydown", function (e) {
    if ((e.key === "Enter" || e.key === " ") && e.target.matches && e.target.matches(".c, .row")) {
      e.preventDefault();
      if (picking) togglePick(e.target); else openViewer(e.target);
    }
  });

  var picking = false;
  var togglePick = function () {};
  var endPick = null;
  var setPickMode = function () {};
  if (own && deckId) (function () {
    var bar = el("div", "bulkbar");
    bar.setAttribute("role", "region");
    bar.setAttribute("aria-label", "Select cards");
    var start = el("button", "btn pickstart", "Select cards");
    start.type = "button";
    start.setAttribute("aria-pressed", "false");
    var tools = el("div", "bulktools");
    tools.hidden = true;
    var count = el("span", "count", "");
    count.setAttribute("aria-live", "polite");
    var all = el("button", "btn-ghost small", "Select all shown");
    all.type = "button";
    var moveSel = el("select");
    moveSel.setAttribute("aria-label", "Move the selected cards to a category");
    var finishSel = el("select");
    finishSel.setAttribute("aria-label", "Set the finish of the selected cards");
    [["", "Set finish…"], ["normal", "Normal"], ["foil", "Foil"], ["etched", "Etched"]].forEach(function (o) {
      var opt = el("option", null, o[1]);
      opt.value = o[0];
      finishSel.appendChild(opt);
    });
    var tagBtn = el("button", "btn", "Color tag…");
    tagBtn.type = "button";
    tagBtn.setAttribute("aria-expanded", "false");
    var rm = el("button", "btn danger", "Remove");
    rm.type = "button";
    var tagForm = el("div", "tagform");
    tagForm.hidden = true;
    var tagName = el("input");
    tagName.type = "text";
    tagName.maxLength = 40;
    tagName.placeholder = "Tag name, e.g. Have";
    tagName.setAttribute("aria-label", "Tag name");
    tagName.setAttribute("list", "deck-tags");
    var known = el("datalist");
    known.id = "deck-tags";
    var tagColour = el("input");
    tagColour.type = "color";
    tagColour.value = "#37d67a";
    tagColour.setAttribute("aria-label", "Tag color");
    var tagApply = el("button", "btn-primary", "Apply tag");
    tagApply.type = "button";
    var tagOff = el("button", "btn-ghost small", "Take tag off");
    tagOff.type = "button";
    [tagName, known, tagColour, tagApply, tagOff].forEach(function (n) { tagForm.appendChild(n); });
    var done = el("button", "btn-ghost small", "Cancel");
    done.type = "button";
    var status = el("p", "status", "");
    status.setAttribute("role", "status");
    [count, all, moveSel, finishSel, tagBtn, rm, done].forEach(function (n) { tools.appendChild(n); });
    var hist = el("span", "histtools");
    hist.setAttribute("role", "group");
    hist.setAttribute("aria-label", "Undo and Redo");
    undoBtnEl = el("button", "btn", "Undo");
    undoBtnEl.type = "button";
    undoBtnEl.title = "Undo the last change saved on this page (Ctrl+Z)";
    undoBtnEl.addEventListener("click", undoLast);
    redoBtnEl = el("button", "btn", "Redo");
    redoBtnEl.type = "button";
    redoBtnEl.title = "Redo the change you undid (Ctrl+Shift+Z or Ctrl+Y)";
    redoBtnEl.addEventListener("click", redoLast);
    hist.appendChild(undoBtnEl);
    hist.appendChild(redoBtnEl);
    syncHist();
    var qrow = $(".toolbar .quickrow");
    (qrow || bar).appendChild(start);
    (qrow || bar).appendChild(hist);
    bar.appendChild(tools);
    bar.appendChild(tagForm);
    bar.appendChild(status);
    cards.parentNode.insertBefore(bar, cards);

    function picked() { return $$(".c.picked, .row.picked", cards); }
    function syncSelects() {
      if (window.MtgSelect) [moveSel, finishSel].forEach(function (c) { window.MtgSelect.refresh(c); });
    }
    function fillMoves() {
      moveSel.textContent = "";
      var first = el("option", null, "Move to…");
      first.value = "";
      moveSel.appendChild(first);
      var seen = Object.create(null);
      deckCats.concat($$(".stack", cards).map(function (st) { return byCategory ? st.getAttribute("data-group") : ""; }), [sideCat])
        .forEach(function (n) {
          if (!n || seen[n]) return;
          seen[n] = true;
          var opt = el("option", null, n);
          opt.value = n;
          moveSel.appendChild(opt);
        });
    }
    function refresh() {
      var n = picked().length;
      count.textContent = n === 1 ? "1 card selected" : n + " cards selected";
      [moveSel, finishSel, tagBtn, rm, tagApply, tagOff].forEach(function (c) { c.disabled = n === 0 || saving || histBusy; });
      syncSelects();
    }
    pickAgain = function () { if (picking && !saving) refresh(); };
    bulkSaid = function () { if (!picking) status.textContent = ""; };
    var pickTurn = 0;
    function setMode(on) {
      pickTurn++;
      picking = on;
      cards.classList.toggle("picking", on);
      bar.classList.toggle("on", on);
      start.setAttribute("aria-pressed", on ? "true" : "false");
      start.hidden = on;
      tools.hidden = !on;
      showTagForm(false);
      $$(".c, .row", cards).forEach(function (c) {
        c.classList.remove("picked");
        if (on) c.setAttribute("aria-pressed", "false"); else c.removeAttribute("aria-pressed");
      });
      if (on) { closeViewer(); if (menu) closeMenu(); fillMoves(); refresh(); all.focus(); } else start.focus();
      status.textContent = "";
    }
    togglePick = function (card) {
      if (isCustom(card)) { toast(CUSTOM_PICK); return; }
      var on = !card.classList.contains("picked");
      card.classList.toggle("picked", on);
      card.setAttribute("aria-pressed", on ? "true" : "false");
      refresh();
    };
    start.addEventListener("click", function () { setMode(true); });
    done.addEventListener("click", function () { setMode(false); });
    endPick = function () { setMode(false); };
    all.addEventListener("click", function () {
      $$(".c, .row", cards).forEach(function (c) {
        if (c.offsetParent === null || isCustom(c)) return;
        c.classList.add("picked");
        c.setAttribute("aria-pressed", "true");
      });
      refresh();
    });
    document.addEventListener("keydown", function (e) { if (picking && e.key === "Escape" && !document.querySelector(".confirmbar, .cardview.open, .deck-toast[role=alertdialog]")) setMode(false); });
    setPickMode = setMode;

    function unique(list, keyOf) {
      var seen = Object.create(null);
      return list.filter(function (c) { var k = keyOf(c); if (seen[k]) return false; seen[k] = true; return true; });
    }
    var PART = 40;
    function inParts(changes, inverses) {
      if (changes.length <= PART) return [{ changes: changes, inverses: inverses }];
      var paired = !!inverses && inverses.length === changes.length && inverses.every(Boolean), rows = [], parts = [];
      var faces = changes.map(function (ch) { return frontFace(ch.card_name); });
      faces.forEach(function (face, i) {
        if (faces.indexOf(face) === i) rows.push(faces.map(function (f, at) { return f === face ? at : -1; }).filter(function (at) { return at >= 0; }));
      });
      rows.forEach(function (own) {
        for (var at = own.splice(0, PART); at.length; at = own.splice(0, PART)) {
          if (!parts.length || parts[parts.length - 1].length + at.length > PART) parts.push([]);
          parts[parts.length - 1] = parts[parts.length - 1].concat(at);
        }
      });
      return parts.map(function (part) {
        return { changes: part.map(function (at) { return changes[at]; }), inverses: paired ? part.map(function (at) { return inverses[at]; }) : null };
      });
    }
    function unpick(changes) {
      picked().forEach(function (c) {
        if (!changes.some(function (ch) { return frontFace(ch.card_name) === frontFace(c.getAttribute("data-card")) && (!ch.relation_id || relNow(ch.relation_id) === rowRel(c)); })) return;
        c.classList.remove("picked");
        c.setAttribute("aria-pressed", "false");
      });
    }
    function run(changes, inverses, what) {
      if (!changes.length) return;
      if (changes.length <= PART || changes[0].action !== "remove") { runParts(changes, inverses, what); return; }
      askRemoval(changes.length).then(function (yes) { if (yes) runParts(changes, inverses, what); });
    }
    function runParts(changes, inverses, what) {
      var parts = inParts(changes, inverses), group = parts.length > 1 ? ++groups : 0, saved = 0, total = changes.length;
      status.className = "status";
      status.textContent = "Saving to Archidekt…";
      refresh();
      [moveSel, finishSel, tagBtn, rm, all, tagApply, tagOff].forEach(function (c) { c.disabled = true; });
      syncSelects();
      var turn = pickTurn;
      var warnings = [];
      var next = function (i) {
        var part = parts[i];
        changes = part.changes;
        return saveEdit(part.changes, part.inverses, { group: group, agreed: group > 0, warnings: warnings.slice() }).then(function (d) {
          if (i === parts.length - 1 || !d || !d.applied) return d;
          saved += part.changes.length;
          warnings = warnings.concat(d.warnings || [], d.already && d.already.length ? alreadyText(d) : [], d.ended ? d.ended.trim() : []);
          if (turn === pickTurn) unpick(part.changes);
          return next(i + 1);
        });
      };
      next(0).then(function (d) {
        if (turn !== pickTurn) { all.disabled = false; status.textContent = ""; refresh(); return; }
        setMode(false);
        status.textContent = d && d.applied ? what : "";
      }).catch(function (err) {
        all.disabled = false;
        var some = saved ? saved + " of the " + total + " cards are saved. " : "";
        if (turn !== pickTurn) {
          status.textContent = "";
          refresh();
          if (some && err && err.message && !err.unknown) err.message = some + err.message;
          showError(err && err.unknown ? Object.assign(err, { message: unknownText("", changes) }) : replayFault(err, changeTo(changes)), "", some && !(err && err.unknown) ? [historyLink()] : []);
          return;
        }
        status.className = "status notice error";
        var truth = truthText(changes, err);
        status.textContent = !err || err.cancelled ? some : some + (err.unknown ? unknownText("", changes) : truth ? truth : (doubted(err) ? "The change: " : some ? "The others were not saved: " : "Could not save: ") + whyNot(err) + ".");
        var acts = err && err.unknown ? unknownActions(err).slice(0, 1) : (err && err.signedOut ? [signInAction()] : []).concat(saved ? historyLink() : []);
        if (acts.length) {
          var line = el("div"), said = el("span", "", status.textContent), row = el("span");
          said.style.flex = "1 1 12rem";
          row.style.cssText = "display:flex;flex-wrap:wrap;gap:.5rem;margin-left:auto";
          acts.forEach(function (a) { row.appendChild(a); });
          status.textContent = "";
          line.style.cssText = "display:flex;flex-wrap:wrap;align-items:center;gap:.5rem .75rem";
          line.appendChild(said);
          line.appendChild(row);
          status.appendChild(line);
        }
        refresh();
      });
    }
    function byNameZone(c) { return frontFace(c.getAttribute("data-card")) + "|" + zoneOf(c); }
    function byRow(c) { return byNameZone(c) + "|" + (rowRel(c) || ""); }
    function showTagForm(open) {
      tagForm.hidden = !open;
      tagBtn.setAttribute("aria-expanded", open ? "true" : "false");
      if (!open) return;
      known.textContent = "";
      var seen = Object.create(null);
      $$("[data-label]", cards).forEach(function (c) {
        var t = splitLabel(c.getAttribute("data-label"));
        if (!t.name || seen[t.name]) return;
        seen[t.name] = t.colour || "#656565";
        var o = el("option");
        o.value = t.name;
        known.appendChild(o);
      });
      tagName.oninput = function () { if (seen[tagName.value.trim()]) tagColour.value = seen[tagName.value.trim()]; };
      tagName.focus();
    }
    tagBtn.addEventListener("click", function () { showTagForm(tagForm.hidden); });
    function tagChanges(name, colour) {
      var changes = [], inverses = [];
      unique(picked(), byRow).forEach(function (c) {
        var cur = splitLabel(c.getAttribute("data-label") || ""), ch = changeFor(c, "set_label");
        if (cur.name === name && (name ? cur.colour === (colour || "").toLowerCase() : !isColoured(cur))) return;
        ch.label = name;
        if (name) ch.color = colour;
        changes.push(ch);
        inverses = inverses.concat(inverseFor(c, ch));
      });
      return { changes: changes, inverses: inverses };
    }
    tagApply.addEventListener("click", function () {
      var name = tagName.value.trim();
      if (!name || name.indexOf(",") >= 0) {
        status.className = "status notice error";
        status.textContent = "A tag needs a name, without commas.";
        tagName.focus();
        return;
      }
      var t = tagChanges(name, tagColour.value);
      if (!t.changes.length) { status.className = "status"; status.textContent = "Those cards already have that tag."; return; }
      run(t.changes, t.inverses, "Tagged " + name + ".");
    });
    tagOff.addEventListener("click", function () {
      var t = tagChanges("", "");
      if (!t.changes.length) { status.className = "status"; status.textContent = "Those cards have no tag."; return; }
      run(t.changes, t.inverses, "Tag taken off.");
    });
    window.MtgDeckTag = function (card) {
      if (!picking) setMode(true);
      if (!card.classList.contains("picked")) togglePick(card);
      showTagForm(true);
    };
    rm.addEventListener("click", function () {
      var list = unique(picked(), byRow);
      var changes = [], inverses = [];
      list.forEach(function (c) {
        var ch = changeFor(c, "remove");
        changes.push(ch);
        if (inverses) { var inv = inverseFor(c, ch); inverses = inv ? inverses.concat(inv) : null; }
      });
      confirmNotes(list).then(function (yes) {
        var n = list.reduce(function (t, c) { return t + savedOf(c).qty; }, 0);
        if (yes) run(changes, inverses, window.MtgText ? window.MtgText.plural(n, "card") + " removed." : "Removed.");
      });
    });
    moveSel.addEventListener("change", function () {
      var to = moveSel.value;
      moveSel.value = "";
      syncSelects();
      if (!to) return;
      var list = unique(picked().filter(function (c) { return (byCategory ? stackOf(c) : catOf(c)) !== to; }), byRow);
      if (!list.length) { status.className = "status"; status.textContent = "Those cards are already in " + to + "."; return; }
      var changes = [], inverses = [];
      list.forEach(function (c) {
        var ch = changeFor(c, "set_category", to);
        changes.push(ch);
        var inv = inverses && inverseFor(c, ch);
        inverses = inv ? inverses.concat(inv) : null;
      });
      run(changes, inverses, "Moved to " + to + ".");
    });
    finishSel.addEventListener("change", function () {
      var to = finishSel.value;
      finishSel.value = "";
      syncSelects();
      if (!to) return;
      var list = unique(picked().filter(function (c) { return zoneOf(c) === "main"; }), byRow);
      if (!list.length) { status.className = "status"; status.textContent = "A finish can be set on cards in the deck itself, not on the maybeboard."; return; }
      var changes = [], inverses = [];
      list.forEach(function (c) {
        var ch = changeFor(c, "set_finish");
        ch.finish = to;
        changes.push(ch);
        var inv = inverses && inverseFor(c, ch);
        inverses = inv ? inverses.concat(inv) : null;
      });
      run(changes, inverses, "Finish set to " + to + ".");
    });
  })();

  (function () {
    var toolbar = $(".toolbar.panel"), controls = toolbar && $(".controls", toolbar), vf = $("#viewform");
    if (!toolbar || !controls || !vf || !window.MtgBox) return;
    var Menu = window.MtgMenu, Box = window.MtgBox;
    var viewBtn = el("button", "btn viewbtn", "");
    viewBtn.type = "button";
    viewBtn.setAttribute("aria-haspopup", "dialog");
    viewBtn.appendChild(icon("layers"));
    viewBtn.appendChild(document.createTextNode("View"));
    viewBtn.appendChild(el("span", "chev", "\u2304"));
    viewBtn.addEventListener("click", openViewSheet);
    var vgrp = own && deckId ? el("span", "vgrp", "") : null;
    (vgrp || controls).appendChild(viewBtn);
    if (vgrp) controls.appendChild(vgrp);
    if (own && deckId) {
      var moreBtn = el("button", "btn toolmore", "");
      moreBtn.type = "button";
      moreBtn.setAttribute("aria-haspopup", "menu");
      moreBtn.setAttribute("aria-label", "More: ways to add cards, Undo and Redo");
      moreBtn.appendChild(Menu ? Menu.icon("more") : icon("more"));
      moreBtn.addEventListener("click", function () {
        if (!Menu) return;
        var items = addWays && !addWays.hasAttribute("aria-disabled") ? addWayItems() : [];
        var sepItem = items.length ? Menu.sep() : null;
        if (sepItem) items.push(sepItem);
        var can = function (b) { return b && !b.hidden && !b.disabled; };
        if (can(undoBtnEl)) items.push(Menu.item("Undo", "history", undoLast));
        if (can(redoBtnEl)) items.push(Menu.item("Redo", "history", redoLast));
        if (items.length && items[items.length - 1] === sepItem) items.pop();
        var r = moreBtn.getBoundingClientRect();
        Menu.open({ head: "Deck tools", label: "Deck tools", items: items, focusBack: moreBtn, anchor: moreBtn }, r.left, r.bottom + 4);
      });
      vgrp.appendChild(moreBtn);
    }
    toolbar.classList.add("compact");
    var hintSeen = 0, hintNow = false;
    try {
      hintNow = sessionStorage.getItem("mtg.movehint.now") === "1";
      hintSeen = parseInt(localStorage.getItem("mtg.movehint.seen") || "0", 10) || 0;
    } catch (e) { hintSeen = 0; }
    if (canDrag && touch && narrow() && (hintNow || hintSeen < 3)) {
      try {
        if (!hintNow) {
          localStorage.setItem("mtg.movehint.seen", String(hintSeen + 1));
          sessionStorage.setItem("mtg.movehint.now", "1");
        }
      } catch (e) {  }
      var hint = el("p", "movehint", "Hold a card to move it to another category.");
      cards.parentNode.insertBefore(hint, cards);
      cards.setAttribute("data-hint-top", "");
    }
    function mirror(sel, label) {
      var row = el("div", "vrow");
      var lab = el("label", null, label);
      var copy = el("select");
      copy.id = "vs-" + sel.name;
      lab.htmlFor = copy.id;
      $$("option", sel).forEach(function (o) {
        var c = el("option", null, o.textContent);
        c.value = o.value;
        copy.appendChild(c);
      });
      copy.value = sel.value;
      copy.addEventListener("change", function () {
        sel.value = copy.value;
        sel.dispatchEvent(new Event("change", { bubbles: true }));
      });
      row.appendChild(lab);
      row.appendChild(copy);
      return row;
    }
    function openViewSheet() {
      var body = el("div", "viewsheet");
      var view = vf.elements.view, group = vf.elements.group, sort = vf.elements.sort;
      if (view) body.appendChild(mirror(view, "Layout"));
      var sizes = $(".cardsize .sizeseg", vf);
      if (sizes) {
        var srow = el("div", "vrow");
        srow.appendChild(el("span", "lbl", "Card size"));
        var seg = el("span", "sizeseg");
        seg.setAttribute("role", "group");
        seg.setAttribute("aria-label", "Card size");
        $$("button", sizes).forEach(function (b) {
          var c = el("button", "", b.textContent);
          c.type = "button";
          c.setAttribute("aria-label", b.getAttribute("aria-label") || b.textContent);
          c.setAttribute("aria-pressed", b.getAttribute("aria-pressed") || "false");
          c.addEventListener("click", function () {
            b.click();
            $$("button", seg).forEach(function (x) { x.setAttribute("aria-pressed", x === c ? "true" : "false"); });
          });
          seg.appendChild(c);
        });
        srow.appendChild(seg);
        body.appendChild(srow);
      }
      if (group) body.appendChild(mirror(group, "Group by"));
      if (sort) body.appendChild(mirror(sort, "Sort by"));
      var q = $("#q", vf);
      if (q) {
        var frow = el("div", "vrow");
        var flab = el("label", null, "Filter");
        var fin = el("input");
        fin.type = "search";
        fin.id = "vs-q";
        flab.htmlFor = fin.id;
        fin.placeholder = q.placeholder || "eg: Sol Ring";
        fin.autocomplete = "off";
        fin.value = q.value;
        fin.addEventListener("input", function () {
          q.value = fin.value;
          q.dispatchEvent(new Event("input", { bubbles: true }));
        });
        frow.appendChild(flab);
        frow.appendChild(fin);
        body.appendChild(frow);
      }
      if (own && deckId) {
        var prow = el("div", "vrow");
        prow.appendChild(el("span", "lbl", "Select cards"));
        var sw = el("label", "switch");
        var swIn = el("input");
        swIn.type = "checkbox";
        swIn.checked = picking;
        swIn.setAttribute("aria-label", "Select cards");
        swIn.addEventListener("change", function () {
          setPickMode(swIn.checked);
          if (swIn.checked) Box.close();
        });
        sw.appendChild(swIn);
        sw.appendChild(el("span", "track"));
        prow.appendChild(sw);
        body.appendChild(prow);
      }
      var done = Box.button("Done", "btn", null, { cancel: true });
      Box.open({ title: "View", body: body, actions: [done], returnFocus: viewBtn });
    }
  })();

  var moveCardFn = null;
  if (own && deckId && canDrag) {
  moveCardFn = moveCard;
  function moveCard(card, target) {
    var from = card.closest(".stack");
    if (!target || !from || target === from) return;
    moveTo(card, target.getAttribute("data-group"), target);
  }

  $$(".c, .row", cards).forEach(function (c) { c.setAttribute("draggable", "true"); });
  var touchPress = false;
  cards.addEventListener("pointerdown", function (e) {
    touchPress = e.pointerType !== "mouse";
    clearStaleDrag();
    var card = e.target.closest(".c, .row");
    if (card) card.setAttribute("draggable", touchPress ? "false" : "true");
  }, true);
  cards.addEventListener("dragstart", function (e) {
    var card = e.target.closest(".c, .row");
    if (!card) return;
    if (picking || touchPress) { e.preventDefault(); return; }
    closeMenu();
    dragged = card;
    nativeDrag = card;
    card.classList.add("dragging");
    cards.classList.add("carddrag");
    try { e.dataTransfer.setData("text/plain", card.getAttribute("data-card")); e.dataTransfer.effectAllowed = "move"; } catch (err) {  }
  });
  cards.addEventListener("dragover", function (e) {
    var st = e.target.closest(".stack");
    if (!dragged || !st) return;
    e.preventDefault();
    $$(".stack.dropping", cards).forEach(function (s) { if (s !== st) s.classList.remove("dropping"); });
    st.classList.add("dropping");
  });
  cards.addEventListener("dragleave", function (e) {
    var st = e.target.closest(".stack");
    if (st && !st.contains(e.relatedTarget)) st.classList.remove("dropping");
  });
  cards.addEventListener("drop", function (e) {
    var st = e.target.closest(".stack");
    if (!dragged || !st) return;
    e.preventDefault();
    st.classList.remove("dropping");
    moveCard(dragged, st);
  });
  cards.addEventListener("dragend", function () {
    if (dragged) dragged.classList.remove("dragging");
    nativeDrag = null;
    cards.classList.remove("carddrag");
    $$(".stack.dropping", cards).forEach(function (s) { s.classList.remove("dropping"); });
    setTimeout(function () { dragged = null; }, 0);
  });
  }

  var hold = null, armed = null, touchCard = null, ghost = null, lastTarget = null, startX = 0, startY = 0;
  var touchX = 0, touchY = 0, ghostW = 0, touchFrame = 0;
  function armTouch(card, x, y) {
    armed = card;
    card.classList.add("held");
    if (navigator.vibrate) navigator.vibrate(20);
    if (!(menu && menuCard === card)) {
      swallowClick = true;
      var r = card.getBoundingClientRect();
      openMenu(card, x == null ? r.left + r.width / 2 : x, y == null ? r.top + r.height / 2 : y);
    }
  }
  function startTouchDrag(t) {
    touchCard = armed;
    dragged = touchCard;
    touchCard.classList.add("dragging");
    ghostW = touchCard.offsetWidth;
    var copy = touchCard.cloneNode(true);
    copy.classList.remove("dragging", "held");
    ghost = el("div", "deckview dragghost");
    ghost.setAttribute("aria-hidden", "true");
    ghost.style.width = ghostW + "px";
    if (copy.classList.contains("row")) {
      var list = el("ul", "plain rows");
      list.appendChild(copy);
      copy = list;
    }
    ghost.appendChild(copy);
    document.body.appendChild(ghost);
    touchX = t.clientX; touchY = t.clientY;
    touchTick();
  }
  function touchTick() {
    touchFrame = 0;
    if (!touchCard) return;
    var dy = edgeStep(touchY, cards);
    if (dy) window.scrollBy(0, dy);
    ghost.style.transform = "translate3d(" + Math.round(touchX - ghostW / 2) + "px," + Math.round(touchY - 40) + "px,0)";
    var under = document.elementFromPoint(touchX, touchY);
    var st = under ? under.closest(".stack") : null;
    if (st && !cards.contains(st)) st = null;
    if (st !== lastTarget) {
      if (lastTarget) lastTarget.classList.remove("dropping");
      if (st) st.classList.add("dropping");
      lastTarget = st;
    }
    if (dy !== null) touchFrame = requestAnimationFrame(touchTick);
  }
  cards.addEventListener("touchstart", function (e) {
    var card = e.target.closest(".c, .row");
    if (!card || e.touches.length !== 1 || picking) return;
    var t = e.touches[0];
    startX = t.clientX; startY = t.clientY;
    if (armed && armed !== card && !touchCard) { armed.classList.remove("held"); armed = null; }
    clearTimeout(hold);
    var hx = t.clientX, hy = t.clientY;
    hold = setTimeout(function () { armTouch(card, hx, hy); }, 350);
  }, { passive: true });
  cards.addEventListener("touchmove", function (e) {
    var t = e.touches[0];
    var moved = Math.abs(t.clientX - startX) > 8 || Math.abs(t.clientY - startY) > 8;
    if (!armed && !touchCard) { if (moved) clearTimeout(hold); return; }
    if (armed && !touchCard) {
      if (!moved) return;
      if (!canDrag) { armed.classList.remove("held"); armed = null; return; }
      if (menu && menuCard === armed) closeMenu();
      else if (menu) return;
      startTouchDrag(t);
    }
    e.preventDefault();
    touchX = t.clientX; touchY = t.clientY;
    if (!touchFrame) touchFrame = requestAnimationFrame(touchTick);
  }, { passive: false });
  function endTouch(e) {
    clearTimeout(hold);
    var wasArmed = armed;
    if (wasArmed) wasArmed.classList.remove("held");
    armed = null;
    if (touchFrame) {
      cancelAnimationFrame(touchFrame);
      touchFrame = 0;
      if (touchCard) { touchTick(); cancelAnimationFrame(touchFrame); touchFrame = 0; }
    }
    if (touchCard) {
      if (lastTarget) { lastTarget.classList.remove("dropping"); if (moveCardFn) moveCardFn(touchCard, lastTarget); }
      touchCard.classList.remove("dragging", "held");
      if (ghost) ghost.remove();
      ghost = null; lastTarget = null; touchCard = null;
      setTimeout(function () { dragged = null; }, 0);
      return;
    }
    if (wasArmed && e.type === "touchcancel") swallowClick = false;
    if (wasArmed && e.type === "touchend") {
      if (e.cancelable) e.preventDefault();
      swallowClick = true;
      setTimeout(function () { swallowClick = false; }, 400);
      if (!(menu && menuCard === wasArmed)) {
        var t = e.changedTouches && e.changedTouches[0];
        var r = wasArmed.getBoundingClientRect();
        openMenu(wasArmed, t ? t.clientX : r.left + r.width / 2, t ? t.clientY : r.top + r.height / 2);
      }
    }
  }
  cards.addEventListener("touchend", endTouch);
  cards.addEventListener("touchcancel", endTouch);

  var UNDO_IN_TOAST = true, PRESELECT_BIGGEST = true;
  (function () {
    var Menu = window.MtgMenu, Box = window.MtgBox;
    if (!own || !deckId || !byCategory || !Menu || !Box || !window.fetch || !window.URLSearchParams) return;
    if (!cards.hasAttribute("data-catinfo")) return;
    var catUrl = "/decks/" + enc(deckId) + "/categories";
    var busy = 0;
    var HISTORY = " Snapshot kept under History.";
    var NO_RECORD = "This category has no record on Archidekt yet, so there is nothing to delete.";
    function q(name) { return "“" + name + "”"; }
    function info() { return readJson("data-catinfo", []); }
    function catNamed(name) { return info().filter(function (c) { return c.name === name; })[0] || null; }
    function fresh(c, name) {
      var all = info();
      return (c.id !== null && c.id !== undefined ? all.filter(function (x) { return x.id === c.id; })[0] : null) ||
        all.filter(function (x) { return x.name === (name || c.name); })[0] || null;
    }
    window.addEventListener("beforeunload", function (ev) { if (busy) { ev.preventDefault(); ev.returnValue = ""; } });
    (window.mtgHolds = window.mtgHolds || []).push(function () { return busy > 0; });
    function post(fields) {
      var fd = new URLSearchParams();
      fd.set("csrf", CSRF); fd.set("json", "1"); fd.set("page", "deck");
      var vf = $("#viewform");
      fd.set("view", vf && vf.elements.view ? vf.elements.view.value : (cards.className.replace("deckview", "").trim().split(" ")[0] || "text"));
      fd.set("sort", vf && vf.elements.sort ? vf.elements.sort.value : "name");
      Object.keys(fields).forEach(function (k) {
        if (Array.isArray(fields[k])) fields[k].forEach(function (v) { fd.append(k, v); });
        else fd.set(k, fields[k]);
      });
      busy++;
      return Fetch.answer(catUrl, { method: "POST", body: fd }).then(function (d) { busy--; return d; });
    }
    function fieldsFor(c, over) {
      var k = c.key, out = {};
      out["was_name_" + k] = c.name;
      out["name_" + k] = over.name !== undefined ? over.name : c.name;
      ["premier", "not_in_deck", "not_in_price"].forEach(function (flag) {
        out["was_" + flag + "_" + k] = c[flag] ? "1" : "0";
        var on = over[flag] !== undefined ? over[flag] : c[flag];
        if (on) out[flag + "_" + k] = "1";
      });
      return out;
    }
    function swap(html) {
      var tpl = document.createElement("template");
      tpl.innerHTML = html;
      var next = tpl.content.querySelector("#cards");
      if (!next) return;
      closeMenu();
      if (picking && endPick) endPick();
      ["data-cats", "data-excluded", "data-side", "data-catinfo", "data-drop", "data-grouping"].forEach(function (a) {
        if (next.hasAttribute(a)) cards.setAttribute(a, next.getAttribute(a)); else cards.removeAttribute(a);
      });
      cards.textContent = "";
      while (next.firstChild) cards.appendChild(next.firstChild);
      deckCats = readJson("data-cats", []);
      excluded = readJson("data-excluded", []);
      sideCat = cards.getAttribute("data-side") || sideCat;
      countHidden();
      wire();
      var filter = $("#q");
      if (filter && filter.value) filter.dispatchEvent(new Event("input"));
    }
    function button(text, onClick, cls) {
      var b = el("button", cls || "btn", text);
      b.type = "button";
      b.addEventListener("click", onClick);
      return b;
    }
    function undoButton(fn) { return button("Undo", function () { dismissToast(); fn(); }); }
    function said(text, undo, opts) {
      opts = opts || {};
      var actions = undo ? [undo] : [];
      toast(text, { actions: actions, ms: opts.ms });
    }
    function failed(d, box) {
      var words = (d && d.message) || "The change could not be saved.";
      if (box) { box.busy(false); box.note(words, true); return; }
      toast(words, { error: true });
    }
    function send(fields, o) {
      o = o || {};
      return post(fields).then(function (d) {
        if (d.needs_confirm) {
          return new Promise(function (resolve) {
            var yes = false;
            Box.confirm({
              title: d.title || "", text: d.text || "", ok: o.ok || "Save", icon: o.danger ? "trash" : "check", danger: !!o.danger,
              cancel: o.danger ? "Keep it" : "Cancel",
              onOk: function () { yes = true; fields.confirmed = "1"; resolve(send(fields, o)); },
              onClose: function () { if (!yes) resolve({ ok: false, cancelled: true }); }
            });
          });
        }
        return d;
      });
    }
    var changing = Promise.resolve();
    function change(c, over, words, box) {
      var turn = Promise.all([changing.catch(function () {}), customQueue]).then(idle);
      changing = turn.then(function () {
        saving = true;
        var end = function () { saving = false; };
        return changeNow(fresh(c) || c, over, words, box).then(function (d) { end(); return d; }, function (err) { end(); throw err; });
      });
      customQueue = changing.then(function () {}, function () {});
      return changing;
    }
    function changeNow(c, over, words, box) {
      var fields = fieldsFor(c, over);
      fields.action = "save";
      return send(fields, { ok: "Save" }).then(function (d) {
        if (d.cancelled) { if (box) box.close(); return; }
        if (!d.ok) { failed(d, box); return; }
        if (box) box.close();
        if (over.name !== undefined && over.name !== c.name) categoryRenamed(c.name, over.name);
        swap(d.cards_html);
        var after = fresh(c, over.name !== undefined ? over.name : c.name);
        var inverse = {};
        if (over.name !== undefined) inverse.name = c.name;
        ["premier", "not_in_deck", "not_in_price"].forEach(function (f) { if (over[f] !== undefined) inverse[f] = c[f]; });
        said(words.done + HISTORY, UNDO_IN_TOAST && after ? undoButton(function () { change(after, inverse, { done: words.undone, undone: words.done }); }) : null);
      });
    }
    function flip(c, flag) {
      var to = !c[flag], over = {};
      over[flag] = to;
      var words = {
        premier: [q(c.name) + " is now a Premier category.", q(c.name) + " is no longer a Premier category."],
        not_in_deck: ["Cards in " + q(c.name) + " no longer count in the deck.", "Cards in " + q(c.name) + " count in the deck again."],
        not_in_price: [q(c.name) + " no longer counts in the price.", q(c.name) + " counts in the price again."]
      }[flag];
      change(c, over, { done: to ? words[0] : words[1], undone: to ? words[1] : words[0] });
    }
    function field(labelText, input, id) {
      var wrap = el("div", "field");
      var lab = el("label", null, labelText);
      input.id = id;
      lab.htmlFor = id;
      wrap.appendChild(lab);
      wrap.appendChild(input);
      return wrap;
    }
    function textInput(value) {
      var i = el("input");
      i.type = "text";
      i.value = value || "";
      i.maxLength = 60;
      i.autocomplete = "off";
      i.required = true;
      return i;
    }
    function cancelButton(text) { return Box.button(text || "Cancel", "btn", null, { cancel: true }); }
    function cleanName(box, input, taken) {
      var name = input.value.replace(/\s+/g, " ").trim();
      if (!name) { box.fieldError(input, "Give the category a name."); return null; }
      if (name.indexOf(",") >= 0) { box.fieldError(input, "A category name can't have a comma."); return null; }
      if (info().some(function (c) { return c.name.toLowerCase() === name.toLowerCase() && c.name !== taken; })) {
        box.fieldError(input, "The deck already has a category named " + q(name) + ". Pick another name.");
        return null;
      }
      return name;
    }
    function renameBox(c, back) {
      var form = el("form", "catform");
      var input = textInput(c.name);
      form.appendChild(field("Name", input, "catname"));
      var ok = Box.button("Rename", "primary", null, { icon: "check" });
      var box = Box.open({ title: "Rename " + q(c.name), body: form, actions: [cancelButton(), ok], returnFocus: back });
      var go = function (e) {
        if (e) e.preventDefault();
        var name = cleanName(box, input, c.name);
        if (!name) return;
        if (name === c.name) { box.close(); return; }
        box.busy(true);
        change(c, { name: name }, { done: "Renamed " + q(c.name) + " to " + q(name) + ".", undone: "Renamed " + q(name) + " back to " + q(c.name) + "." }, box);
      };
      ok.addEventListener("click", go);
      form.addEventListener("submit", go);
      input.focus();
      input.select();
    }
    function check(labelText, on, name) {
      var lab = el("label", "check");
      var c = el("input");
      c.type = "checkbox"; c.name = name; c.checked = !!on;
      lab.appendChild(c);
      lab.appendChild(document.createTextNode(" " + labelText));
      return lab;
    }
    function addBox(back) {
      var form = el("form", "catform");
      var input = textInput("");
      form.appendChild(field("Name", input, "catname"));
      var sw = el("div", "ds-sw");
      sw.setAttribute("role", "group");
      sw.setAttribute("aria-label", "Switches of the new category");
      var premier = check("Premier", false, "premier"), inDeck = check("In deck", true, "in_deck"), inPrice = check("In price", true, "in_price");
      sw.appendChild(premier); sw.appendChild(inDeck); sw.appendChild(inPrice);
      [premier, inDeck, inPrice].forEach(function (c) { c.style.marginBottom = "0"; });
      form.appendChild(sw);
      var ok = Box.button("Add category", "primary", null, { icon: "plus" });
      var box = Box.open({ title: "Add a category", body: form, actions: [cancelButton(), ok], returnFocus: back });
      form.parentNode.style.marginBottom = "calc(-4px - (var(--ctl) - 1.425rem) / 2)";
      var go = function (e) {
        if (e) e.preventDefault();
        var name = cleanName(box, input);
        if (!name) return;
        var fields = { action: "create", category: name };
        if (premier.firstChild.checked) fields.premier = "1";
        if (!inDeck.firstChild.checked) fields.not_in_deck = "1";
        if (!inPrice.firstChild.checked) fields.not_in_price = "1";
        box.busy(true);
        send(fields, { ok: "Add category" }).then(function (d) {
          if (d.cancelled) { box.close(); return; }
          if (!d.ok) { failed(d, box); return; }
          box.close();
          swap(d.cards_html);
          var made = catNamed(name);
          var st = ensureStack(name);
          if (st) focusNear(st);
          said("Added " + q(name) + ". Move cards into it from their menu, or drag them." + HISTORY,
            UNDO_IN_TOAST && made && made.record ? undoButton(function () { removeAgain(made); }) : null);
        });
      };
      ok.addEventListener("click", go);
      form.addEventListener("submit", go);
      input.focus();
    }
    function removeAgain(c) {
      post({ action: "delete", delete: String(c.id), confirmed: "1" }).then(function (d) {
        if (!d.ok) { failed(d); return; }
        swap(d.cards_html);
        said("Removed " + q(c.name) + " again." + HISTORY);
      });
    }
    function templateBox(back) {
      var form = el("form", "catform tplform");
      var tree = el("div", "tree");
      var wait = el("p", "muted small loading", "Reading your templates from Archidekt…");
      wait.setAttribute("role", "status");
      tree.appendChild(wait);
      var says = el("p", null, "Each ticked template becomes a category with the template's name and switches; after that the two are not linked.");
      form.appendChild(says);
      form.appendChild(tree);
      var ok = Box.button("Add categories", "primary", null, { icon: "plus" });
      ok.disabled = true;
      var box = Box.open({ title: "Add from a template", body: form, actions: [cancelButton(), ok], returnFocus: back });
      var picked = function () { return $$("input[name=template]:checked", form).map(function (i) { return i.value; }); };
      var count = function () {
        var n = picked().length;
        Box.setText(ok, n === 0 ? "Add categories" : "Add " + n + (n === 1 ? " category" : " categories"));
        ok.disabled = n === 0;
      };
      Menu.getJSON("/decks/api/templates").then(function (d) {
        tree.textContent = "";
        if (!d || !d.ok) { tree.appendChild(el("p", "muted small", (d && d.message) || "Your templates could not be read.")); return; }
        var have = info().map(function (c) { return c.name.toLowerCase(); });
        var free = (d.templates || []).filter(function (t) { return t.name && have.indexOf(t.name.toLowerCase()) < 0; });
        if (!free.length) {
          var all = !!(d.templates || []).length;
          var why = el("p", "", all ? "Every template's name is already a category in this deck." : "You have no category templates yet. ");
          why.id = "cat-tpl-why";
          if (!all) {
            var make = el("a", "tlink", "Make one under Binder › Lists › Category templates");
            make.href = "/lists/templates";
            why.appendChild(make);
            why.appendChild(document.createTextNode("."));
          }
          says.hidden = true;
          tree.appendChild(why);
          ok.setAttribute("aria-describedby", why.id);
          return;
        }
        free.forEach(function (t) {
          var lab = el("label", "check");
          var c = el("input");
          c.type = "checkbox"; c.name = "template"; c.value = t.name;
          lab.appendChild(c);
          lab.appendChild(document.createTextNode(" " + t.name));
          tree.appendChild(lab);
        });
        box.focusFirst();
      }, function (x) { tree.textContent = ""; tree.appendChild(el("p", "muted small", window.MtgFetch.problem(x, "your templates could not be read").text)); });
      form.addEventListener("change", count);
      var go = function (e) {
        if (e) e.preventDefault();
        var names = picked();
        if (!names.length) { box.note("Tick at least one template.", true); return; }
        box.busy(true);
        send({ action: "template", template: names }, { ok: "Add categories" }).then(function (d) {
          if (d.cancelled) { box.close(); return; }
          if (!d.ok) { failed(d, box); return; }
          box.close();
          swap(d.cards_html);
          names.forEach(function (n) { ensureStack(n); });
          said((names.length === 1 ? "Added " + q(names[0]) + "." : "Added " + names.length + " categories: " + names.join(", ") + ".") + HISTORY);
        });
      };
      ok.addEventListener("click", go);
      form.addEventListener("submit", go);
    }
    function targetsFor(c) {
      var others = info().filter(function (x) { return x.name !== c.name; });
      others.sort(function (a, b) { return b.cards - a.cards || a.name.localeCompare(b.name); });
      return others;
    }
    function targetWords(t, n, c) {
      var one = n === 1, cards = one ? "card" : "cards", stay = one ? "stays" : "stay", move = one ? "moves" : "move", join = one ? "joins" : "join";
      var out = !!(c && c.not_in_deck), cmdr = !!(c && (c.premier || c.commander)) && !out;
      var its = "Its " + n + " " + cards + " ", commanders = one ? "a commander" : "commanders", become = one ? "becomes" : "become";
      var typed = one ? "; with no other category it is listed by type" : "; those with no other category are listed by type";
      var ends = cmdr ? (one ? " and is no longer a commander." : " and are no longer commanders.") : ".";
      if (!t) {
        if (out) return { label: "Without this category (joins the deck)", sentence: its + join + " the deck without this category" + typed + "." };
        return { label: "Without this category", sentence: its + stay + " in the deck without this category" + typed + (cmdr ? "," : "") + ends };
      }
      if (t.premier || t.commander) {
        if (cmdr) return { label: t.name + " (" + (one ? "stays a commander" : "stay commanders") + ")", sentence: its + move + " to " + q(t.name) + " and " + stay + " " + commanders + "." };
        var makes = t.name + " (makes " + (one ? "it a commander" : "them commanders") + ")";
        if (out) return { label: makes, sentence: its + join + " the deck in " + q(t.name) + " and " + become + " " + commanders + "." };
        return { label: makes, sentence: its + move + " to " + q(t.name) + " and " + become + " " + commanders + "." };
      }
      if (t.not_in_deck) {
        if (out) return { label: t.name + " (still out of the deck)", sentence: its + move + " to " + q(t.name) + ", still out of the deck." };
        return { label: t.name + " (leaves the deck)", sentence: its + move + " to " + q(t.name) + ", out of the deck" + ends };
      }
      if (out) return { label: t.name + " (joins the deck)", sentence: its + join + " the deck, in " + q(t.name) + "." };
      return { label: t.name, sentence: its + stay + " in the deck, in " + q(t.name) + ends };
    }
    function deleteBox(c, back) {
      var body = el("div");
      var n = c.cards, select = null, sentence = null;
      if (n) {
        sentence = el("p", null, "");
        body.appendChild(sentence);
        select = el("select");
        var targets = targetsFor(c);
        var plain = targets.filter(function (t) { return !t.premier && !t.commander && !t.not_in_deck === !c.not_in_deck; })[0] || null;
        var pick = PRESELECT_BIGGEST ? plain : null;
        var none = el("option", null, targetWords(null, n, c).label);
        none.value = "";
        none.selected = !pick;
        select.appendChild(none);
        targets.forEach(function (t) {
          var o = el("option", null, targetWords(t, n, c).label);
          o.value = t.name;
          if (pick && t.name === pick.name) o.selected = true;
          select.appendChild(o);
        });
        var say = function () { sentence.textContent = targetWords(catNamed(select.value), n, c).sentence; };
        select.addEventListener("change", say);
        say();
        body.appendChild(field("Move " + (n === 1 ? "it" : "them") + " to", select, "catmove"));
      }
      body.appendChild(el("p", "muted small", "Saved to Archidekt at once; a snapshot from just before is kept under History."));
      var ok = Box.button("Delete category", "danger", null, { icon: "trash" });
      var box = Box.open({ title: "Delete " + q(c.name) + "?", body: body, actions: [cancelButton("Keep it"), ok], returnFocus: back });
      ok.addEventListener("click", function () {
        var fields = { action: "delete", delete: String(c.id), move_ok: "1" };
        var to = select ? select.value : "";
        if (to) fields.move_cards_to = to; else if (select) fields.no_category = "1";
        box.busy(true);
        send(fields, { ok: "Delete category", danger: true }).then(function (d) {
          if (d.cancelled) { box.close(); return; }
          if (!d.ok) { failed(d, box); return; }
          box.close();
          swap(d.cards_html);
          var where = !n ? "" : to ? " Its " + (n === 1 ? "card is" : n + " cards are") + " in " + q(to) + "." : " Its " + (n === 1 ? "card is" : n + " cards are") + " without it now.";
          var words = "Deleted " + q(c.name) + "." + where + HISTORY;
          var undo = null;
          if (d.undo_html) {
            var holder = el("span");
            holder.innerHTML = d.undo_html;
            undo = holder.firstElementChild;
          }
          said(words, undo, { ms: 30000 });
        });
      });
      if (select) select.focus(); else box.focusFirst();
    }
    function tick(text, on, onClick) {
      var b = Menu.item(text, on ? "check" : "", onClick, { cls: on ? "on" : "" });
      if (!on) { var slot = el("span", "ic-slot"); slot.setAttribute("aria-hidden", "true"); b.insertBefore(slot, b.firstChild); }
      b.setAttribute("role", "menuitemcheckbox");
      b.setAttribute("aria-checked", on ? "true" : "false");
      return b;
    }
    function openCatMenu(head, x, y) {
      var stack = head.closest(".stack"), name = stack ? stack.getAttribute("data-group") : "";
      var c = catNamed(name), back = $(".kebab", head) || head;
      var items = [];
      if (quickForm) {
        items.push(Menu.item("Add a card here", "plus", function () { Menu.whenClosed(function () { addHere(name); }); }));
        items.push(Menu.sep());
      }
      if (c) items.push(Menu.item("Rename…", "edit", function () { renameBox(c, back); }));
      items.push(Menu.item("Add category…", "plus", function () { addBox(back); }));
      items.push(Menu.item("Add from a template…", "decks", function () { templateBox(back); }));
      if (c) {
        items.push(Menu.sep());
        items.push(tick("Premier", c.premier, function () { flip(c, "premier"); }));
        items.push(tick("In deck", !c.not_in_deck, function () { flip(c, "not_in_deck"); }));
        items.push(tick("In price", !c.not_in_price, function () { flip(c, "not_in_price"); }));
      }
      if (c) items.push(Menu.sep());
      if (c) items.push(Menu.item("Delete…", "trash", function () { deleteBox(c, back); }, { danger: true, disabled: !c.record, title: NO_RECORD }));
      Menu.open({ head: name, label: "Category: " + name, items: items, focusBack: back }, x, y);
    }
    function wire() {
      $$(".stackhead details.catdd", cards).forEach(function (dd) {
        var st = dd.closest(".stack"), name = st ? st.getAttribute("data-group") : "";
        var k = Menu.kebab("Options for " + name);
        dd.replaceWith(k);
      });
      var add = $(".addcat", cards);
      if (add) add.addEventListener("click", function (e) {
        if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button) return;
        e.preventDefault();
        addBox(add);
      });
    }
    wire();
    Menu.bind(cards, {
      itemOf: function (n) { var h = n && n.closest ? n.closest(".stackhead") : null; return h && cards.contains(h) ? h : null; },
      skip: "a, .kebab",
      button: ".stackhead .kebab",
      open: openCatMenu
    });
  })();
  }

})();

(function () {
  "use strict";
  var PRESS = "Import & Replace.";
  var STEPS = ["On EDHPlay, go to My Decks, choose Add Deck, then open the new deck.",
    "Press Import, paste, then press " + PRESS];
  var COPIED = "Deck list copied. On EDHPlay: My Decks, Add Deck, open the deck, Import, paste, then " + PRESS;
  function copyNow(text) {
    var area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.top = "-1000px";
    document.body.appendChild(area);
    area.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    area.remove();
    if (ok) return Promise.resolve(true);
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).then(function () { return true; }, function () { return false; });
    }
    return Promise.resolve(false);
  }
  try { localStorage.removeItem("mtg.edhplay.tip"); } catch (e) {  }
  var STEPS_SEEN = "edhplay.steps";
  function stepsSeen() { return !!(window.MtgPrefs && window.MtgPrefs.get(STEPS_SEEN) === true); }
  function make(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    var parts = String(text || "").split(PRESS);
    parts.forEach(function (part, i) {
      if (part) e.appendChild(document.createTextNode(part));
      if (i === parts.length - 1) return;
      var last = e.appendChild(document.createElement("span"));
      last.style.display = "inline-block";
      var held = last.appendChild(document.createElement("span"));
      held.style.display = "inline-block";
      held.textContent = "Import &";
      last.appendChild(document.createTextNode(" Replace."));
    });
    return e;
  }
  function cutLine(cut, leftOut) {
    return (cut === 1 ? "1 sideboard card is" : cut + " sideboard cards are")
      + " left out to fit EDHPlay's 15-card limit: " + leftOut + ".";
  }
  function note(lines, kind) {
    var old = document.querySelector(".edhplay-toast");
    if (old) old.remove();
    var t = make("div", "toast deck-toast edhplay-toast" + (kind ? " " + kind : ""));
    t.setAttribute("role", kind === "error" ? "alert" : "status");
    var msg = make("div", "msg");
    lines.forEach(function (line) { msg.appendChild(make("span", "", line)); });
    t.appendChild(msg);
    var x = make("button", "close icon-only", "×");
    x.type = "button";
    x.setAttribute("aria-label", "Dismiss");
    x.addEventListener("click", function () { t.remove(); });
    t.appendChild(x);
    document.body.appendChild(t);
    if (!kind) setTimeout(function () { t.remove(); }, 8000);
  }
  function fetchList(src) {
    return window.MtgFetch.answer(src, { what: "the deck list could not be loaded" }).then(function (d) {
      if (d && d.ok && typeof d.list === "string") return d;
      if (d.signedOut || d.noConnection) { var out = new Error(d.message); out.signedOut = !!d.signedOut; throw out; }
      if (window.console) console.warn("Play on EDHPlay: the deck list request failed (HTTP " + d.status + ")" + (d && d.message ? ": " + d.message : ""));
      throw new Error("The deck list couldn't be loaded.");
    });
  }
  var dialog = null, back = null, dialogLayer = null, Layers = window.MtgLayers;
  function close(fromBack) {
    if (!dialog) return;
    dialog.remove();
    dialog = null;
    var layer = dialogLayer;
    dialogLayer = null;
    if (layer && fromBack !== true && Layers) Layers.release(layer);
    document.removeEventListener("keydown", onKey, true);
    if (back && back.isConnected) back.focus();
    back = null;
  }
  function onKey(e) {
    if (!dialog) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); return; }
    if (e.key === "Tab") {
      var f = dialog.querySelectorAll("a[href],button:not([disabled]),summary");
      var first = f[0], last = f[f.length - 1];
      if (!dialog.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
      else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  }
  function open(link) {
    close();
    var old = document.querySelector(".edhplay-toast");
    if (old) old.remove();
    back = link.getClientRects().length ? link : (document.querySelector(".banner .decktestbtn") || link);
    var data = null;
    dialog = make("div", "picker edhplay-dialog");
    var mine = dialog;
    dialog.addEventListener("click", function (e) { if (e.target === dialog) close(); });
    var box = make("div", "pickbox");
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-modal", "true");
    box.setAttribute("aria-labelledby", "edhplay-title");
    var head = make("div", "head");
    var h = make("h2", "", "Play on EDHPlay");
    h.id = "edhplay-title";
    var x = make("button", "close icon-only", "×");
    x.type = "button";
    x.setAttribute("aria-label", "Close");
    x.title = "Close";
    x.addEventListener("click", close);
    var hold = make("div", "xhold");
    hold.appendChild(x);
    head.appendChild(h);
    box.appendChild(hold);
    box.appendChild(head);
    var how = make("details", "disclosure edhplay-steps");
    how.open = !stepsSeen();
    how.appendChild(make("summary", "fold-btn", "How to import"));
    var steps = make("ol", "ui-steps");
    STEPS.forEach(function (s) { steps.appendChild(make("li")).appendChild(make("span", "", s)); });
    how.appendChild(steps);
    box.appendChild(how);
    var spot = make("div", "edhplay-state");
    spot.hidden = true;
    box.appendChild(spot);
    box.appendChild(make("p", "muted small", "The maybeboard and tokens aren't sent."));
    var acts = make("div", "acts");
    var go = make("a", "btn btn-primary", "Copy and Open EDHPlay.com");
    go.href = link.href;
    go.target = "_blank";
    go.rel = "noreferrer noopener";
    acts.appendChild(go);
    box.appendChild(acts);
    dialog.appendChild(box);
    document.body.appendChild(dialog);
    if (Layers) dialogLayer = Layers.open({ name: "box", close: function () { if (dialog === mine) close(true); } });
    document.addEventListener("keydown", onKey, true);
    function waiting(on) {
      if (on) { go.setAttribute("aria-disabled", "true"); go.setAttribute("aria-busy", "true"); }
      else go.removeAttribute("aria-busy");
    }
    function load() {
      spot.textContent = "";
      spot.hidden = true;
      waiting(true);
      fetchList(link.getAttribute("data-src")).then(function (d) {
        if (dialog !== mine) return;
        data = d;
        waiting(false);
        go.removeAttribute("aria-disabled");
        if (d.left_count) {
          spot.appendChild(make("p", "notice warn", cutLine(d.left_count, d.left_out)));
          spot.hidden = false;
        }
        if (d.no_commander) {
          spot.appendChild(make("p", "notice", "Choose your commander on EDHPlay."));
          spot.hidden = false;
        }
        if (d.companion) {
          spot.appendChild(make("p", "notice", "Set your companion on EDHPlay."));
          spot.hidden = false;
        }
      }, function (err) {
        if (dialog !== mine) return;
        waiting(false);
        var p = make("p", "notice error");
        p.setAttribute("role", "alert");
        p.appendChild(make("span", "", err.message));
        if (err.signedOut) p.appendChild(window.MtgFetch.signInLink("btn small"));
        else {
          var again = make("button", "btn small", "Try again");
          again.type = "button";
          again.addEventListener("click", function () { load(); go.focus(); });
          p.appendChild(again);
        }
        spot.appendChild(p);
        spot.hidden = false;
      });
    }
    go.addEventListener("click", function (e) {
      if (!data) { e.preventDefault(); return; }
      var copied = copyNow(data.list);
      var cut = data.left_count || 0, leftOut = data.left_out || "";
      if (window.MtgPrefs && !stepsSeen()) window.MtgPrefs.set(STEPS_SEEN, true);
      close();
      copied.then(function (ok) {
        if (!ok) {
          note(["The deck list couldn't be copied here. Use More, then Export deck, to copy it."], "error");
          return;
        }
        var lines = [COPIED];
        if (cut) lines.push(cutLine(cut, leftOut));
        note(lines, cut ? "warn" : "");
      });
    });
    load();
    go.focus();
  }
  document.addEventListener("click", function (e) {
    var link = e.target.closest && e.target.closest("a[data-edhplay]");
    if (!link || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
    e.preventDefault();
    open(link);
  });
})();

(function () {
  "use strict";
  var Menu = window.MtgMenu, Box = window.MtgBox;
  var banner = document.querySelector(".banner[data-deck-id]");
  if (!Menu || !Box || !banner) return;
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  var el = Menu.el, item = Menu.item, link = Menu.link, sep = Menu.sep, enc = encodeURIComponent;
  var d = {
    id: banner.getAttribute("data-deck-id"),
    name: banner.getAttribute("data-deck-name") || "Unnamed deck",
    own: banner.getAttribute("data-own") === "1",
    can: banner.getAttribute("data-can") === "1",
    forge: banner.getAttribute("data-forge") === "1",
    making: banner.getAttribute("data-making") === "1"
  };
  var more = $("details.deckmore", banner);
  var btn = el("button", "btn deckmenu", "");
  btn.type = "button";
  btn.setAttribute("aria-haspopup", "menu");
  btn.setAttribute("aria-label", "More: the deck menu");
  btn.appendChild(Menu.icon("more"));
  btn.appendChild(document.createTextNode(" More"));
  if (more) more.parentNode.insertBefore(btn, more); else $(".actions", banner) && $(".actions", banner).appendChild(btn);
  banner.setAttribute("data-menu-ready", "");

  function openBox(id) { return function () { Box.openElement(id, { returnFocus: btn }); }; }
  function submit(sel) {
    return function () {
      var f = $(sel, banner);
      if (!f) return;
      Menu.whenClosed(function () { if (f.requestSubmit) f.requestSubmit(); else f.submit(); });
    };
  }
  function go(href) { Menu.whenClosed(function () { location.assign(href); }); }
  function cancelButton(text) { return Box.button(text || "Cancel", "btn", null, { cancel: true }); }
  function failed(box, r) { box.busy(false); box.note((r && r.message) || "The gateway could not be reached. Check your connection and try again.", true); }

  function renameDeck() {
    var input = el("input");
    input.type = "text"; input.value = d.name; input.autocomplete = "off"; input.maxLength = 200; input.id = "dk-name";
    var wrap = el("div", "field");
    var lab = el("label", null, "New name"); lab.htmlFor = "dk-name";
    wrap.appendChild(lab); wrap.appendChild(input);
    var ok = Box.button("Rename", "primary", function () {
      var name = input.value.trim();
      if (!name) { box.fieldError(input, "Give the deck a name."); return; }
      box.busy(true);
      Menu.post("/decks/api/decks/" + enc(d.id) + "/rename", { name: name }).then(function (r) {
        if (!r.ok) return failed(box, r);
        go("/decks/" + enc(d.id) + "?ok=saved");
      }, function () { failed(box); });
    }, { icon: "check" });
    var box = Box.open({ title: "Rename deck", body: wrap, actions: [cancelButton(), ok], returnFocus: btn });
    input.select();
  }
  function moveDeck() {
    var p = el("p", "muted loading", "Reading from Archidekt…");
    p.setAttribute("role", "status");
    var box = Box.open({ title: "Move “" + d.name + "”", body: p, actions: [cancelButton()], returnFocus: btn });
    Menu.getJSON("/decks/api/folders").then(function (info) {
      if (!info.ok) return failed(box, info);
      var sel = el("select"); sel.id = "dk-folder";
      (info.folders || []).forEach(function (f) {
        var o = el("option", null, (f.depth ? " ".repeat(f.depth) : "") + (f.name || ""));
        o.value = String(f.id);
        sel.appendChild(o);
      });
      var wrap = el("div", "field");
      var lab = el("label", null, "Folder"); lab.htmlFor = "dk-folder";
      wrap.appendChild(lab); wrap.appendChild(sel);
      var ok = Box.button("Move", "primary", function () {
        box.busy(true);
        Menu.post("/decks/api/decks/" + enc(d.id) + "/move", { folder_id: sel.value }).then(function (r) {
          if (!r.ok) return failed(box, r);
          go("/decks/" + enc(d.id) + "?ok=moved");
        }, function () { failed(box); });
      }, { icon: "folder" });
      box.setBody(wrap);
      box.setActions([cancelButton(), ok]);
      box.focusFirst();
    }, function () { failed(box); });
  }

  function head(text) { return el("div", "ghead", text); }
  var PACKAGE_IN_MENU = false, PDF_IN_EXPORT = true, ONE_CONTESTS_ITEM = true, SHARE_SECOND = true;
  function items() {
    var id = enc(d.id), out = [], edits = d.own && !d.making;
    if (edits) {
      out.push(head("This deck"));
      out.push(item("Rename…", "edit", renameDeck));
      out.push(item("Move to folder…", "folder", moveDeck));
      if (PACKAGE_IN_MENU && d.can && document.getElementById("package")) out.push(item("Add a package…", "package", extras("package")));
      out.push(link("Deck settings", "settings", "/decks/" + id + "/settings"));
      out.push(sep());
    }
    var shareItems = [head(SHARE_SECOND ? "Share" : "Share and print"), item("Share…", "send", share)];
    if (d.can) shareItems.push(item("Export…", "download", openBox("export")));
    if (!PDF_IN_EXPORT && d.can && document.getElementById("pdf")) shareItems.push(item("Registration PDF…", "pdf", extras("pdf")));
    shareItems.push(link("Open on Archidekt", "external", "https://archidekt.com/decks/" + id, { ext: true }));
    var look = [head("Look into it"), link("Deck stats", "report", "/decks/" + id + "#stats"), link("Deck reports", "stats", "/reports?deck_id=" + id)];
    look.push(link("History", "history", "/history?deck_id=" + id));
    if (d.can) look.push(item("Compare with…", "layers", function () { window.MtgDeckCompare({ id: d.id, name: d.name, focus: btn }); }));
    if (Menu.enabled && Menu.enabled() && window.MtgDeckWatch) look.push(item("Watch deck price", "eye", function () { window.MtgDeckWatch(d.id); }));
    if (SHARE_SECOND) out = out.concat(shareItems, [sep()], look);
    else out = out.concat(look, [sep()], shareItems);
    var community = [];
    if (d.own && d.can && document.getElementById("help")) {
      community.push(item("Deck help…", "hand", extras("help")));
      if (ONE_CONTESTS_ITEM) community.push(item("Contests…", "trophy", contests));
      else {
        community.push(item("Enter in a contest…", "trophy", extras("contest")));
        community.push(item("Withdraw from a contest…", "trophy", extras("withdraw")));
      }
    }
    if (d.can && document.getElementById("report")) community.push(item("Report deck…", "flag", extras("report")));
    if (community.length) { out.push(sep()); out.push(head("Community")); out = out.concat(community); }
    if (edits) {
      out.push(sep());
      out.push(item("Delete deck…", "trash", openBox("delete"), { danger: true }));
    }
    return out;
  }
  function contests() {
    var rows = el("div", "sharebox");
    function row(text, ic, note, which) {
      var b = el("button", "btn sharerow", "");
      b.type = "button";
      b.appendChild(Menu.icon(ic));
      b.appendChild(el("span", "t", text));
      if (note) b.appendChild(el("small", "", note));
      b.addEventListener("click", function () {
        Box.close();
        setTimeout(extras(which), 60);
      });
      rows.appendChild(b);
    }
    row("Enter this deck in a contest…", "trophy", "with a summary of the deck", "contest");
    row("Withdraw from a contest…", "x", "takes the deck's entry back", "withdraw");
    Box.open({ title: "Contests: “" + d.name + "”", body: rows, actions: [cancelButton("Close")], returnFocus: btn });
  }
  var regpdf = $("#export .regpdf");
  if (regpdf) regpdf.addEventListener("click", function (e) {
    if (!window.MtgDeckExtras || !document.getElementById("pdf")) return;
    e.preventDefault();
    Box.close();
    setTimeout(extras("pdf"), 60);
  });

  function deckList() {
    return fetch("/decks/" + enc(d.id) + "/edhplay.json", { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : {}; })
      .then(function (j) { return j && j.ok && typeof j.list === "string" ? j.list : ""; }, function () { return ""; });
  }
  function share() {
    var gw = location.origin + "/decks/" + enc(d.id), ar = "https://archidekt.com/decks/" + enc(d.id);
    var N = window.MtgNative;
    if (N && typeof N.share === "function") {
      deckList().then(function (list) { N.share(d.name, ar, gw, list); });
      return;
    }
    var rows = el("div", "sharebox");
    function row(text, ic, note, run) {
      var b = el("button", "btn sharerow", "");
      b.type = "button";
      b.appendChild(Menu.icon(ic));
      b.appendChild(el("span", "t", text));
      if (note) b.appendChild(el("small", "", note));
      b.addEventListener("click", run);
      rows.appendChild(b);
    }
    if (navigator.share) row("Share…", "send", "", function () {
      navigator.share({ title: d.name, text: d.name, url: ar }).catch(function () {  });
    });
    row("Copy gateway link", "link", "for members", function () { Menu.copyAndSay(gw, "Gateway link copied."); });
    var opens = { "private": "only you can open it", unlisted: "anyone with the link" }[banner.getAttribute("data-privacy")];
    row("Copy Archidekt link", "link", opens || "anyone can open it", function () { Menu.copyAndSay(ar, "Archidekt link copied."); });
    row("Copy deck list", "copy", "EDHPlay and most sites", function () {
      deckList().then(function (list) {
        if (list) Menu.copyAndSay(list, "Deck list copied.");
        else Menu.toast("The deck list couldn't be loaded. Use Export instead.");
      });
    });
    Box.open({ title: "Share “" + d.name + "”", body: rows, actions: [cancelButton("Close")], returnFocus: btn });
  }

  var testDd = $("details.decktest", banner);
  var testBtn = null;
  if (testDd) {
    testBtn = el("button", "btn decktestbtn", "");
    testBtn.type = "button";
    testBtn.setAttribute("aria-haspopup", "menu");
    testBtn.appendChild(Menu.icon("play"));
    var testLbl = el("span", "", "Test and play");
    testBtn.appendChild(testLbl);
    testDd.parentNode.insertBefore(testBtn, testDd);
    testBtn.addEventListener("click", function () {
      var id = enc(d.id), t = [head("On the gateway"), link("Goldfish", "layers", "/decks/" + id + "/goldfish")];
      if (d.can) t.push(item("Run test", "stats", submit("#fullf")));
      if (d.forge) t.push(item("Solo test only", "stats", submit("#solof")));
      t.push(sep());
      t.push(head("On other sites"));
      t.push(link("Playtest on Archidekt", "play", "https://archidekt.com/playtester-v2/" + id, { ext: true }));
      var edh = $("a[data-edhplay]", testDd);
      if (edh) t.push(item("Play on EDHPlay", "play", function () { Menu.whenClosed(function () { edh.click(); }); }));
      var r = testBtn.getBoundingClientRect();
      Menu.open({ head: "Test and play", label: "Test and play: " + d.name, items: t, focusBack: testBtn, anchor: testBtn }, r.left, r.bottom + 4);
    });
  }

  function extras(which) {
    return function () {
      var X = window.MtgDeckExtras;
      if (X) X.open(which, { returnFocus: btn });
      else go("/decks/" + enc(d.id) + "/" + ({ pdf: "registration", report: "report-to-archidekt" }[which] || which));
    };
  }
  function open(_it, x, y) {
    Menu.open({ head: d.name, label: "Deck: " + d.name, items: items(), focusBack: btn }, x, y);
  }
  Menu.bind(banner, {
    itemOf: function (n) { return n && n.closest ? n.closest(".banner[data-deck-id]") : null; },
    skip: "a,button,form,input,select,textarea",
    button: ".deckmenu",
    open: open
  });

  var xb = $("#export");
  if (xb) xb.addEventListener("click", function (e) {
    var t = e.target.closest("[role=tab][data-tab]");
    if (!t) return;
    $$("[role=tab]", xb).forEach(function (o) { o.setAttribute("aria-selected", o === t ? "true" : "false"); });
    $$(".xpane", xb).forEach(function (p) { p.hidden = p.getAttribute("data-pane") !== t.getAttribute("data-tab"); });
    $$("[data-pane-btn]", xb).forEach(function (b) { b.hidden = b.getAttribute("data-pane-btn") !== t.getAttribute("data-tab"); });
  });
})();
