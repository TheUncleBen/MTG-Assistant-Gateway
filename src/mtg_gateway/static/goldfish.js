(function () {
  "use strict";
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  var dataNode = $("#goldfish-data");
  if (!dataNode) return;
  var deck;
  try { deck = JSON.parse(dataNode.textContent); } catch (e) { return; }
  var CardView = window.MtgCardView;

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function plural(n, word) { return n + " " + word + (n === 1 ? "" : "s"); }
  function randomBelow(n) {
    if (window.crypto && window.crypto.getRandomValues) {
      var buf = new Uint32Array(1), limit = Math.floor(4294967296 / n) * n;
      do { window.crypto.getRandomValues(buf); } while (buf[0] >= limit);
      return buf[0] % n;
    }
    return Math.floor(Math.random() * n);
  }
  function shuffle(list) {
    for (var i = list.length - 1; i > 0; i--) {
      var j = randomBelow(i + 1), t = list[i];
      list[i] = list[j]; list[j] = t;
    }
    return list;
  }

  var cards = {}, all = [], commanders = [], next = 1;
  function add(card, isCommander) {
    var id = "c" + next++;
    cards[id] = { id: id, card: card, commander: !!isCommander };
    return id;
  }
  (deck.commanders || []).forEach(function (c) { commanders.push(add(c, true)); });
  (deck.library || []).forEach(function (c) {
    for (var i = 0; i < (c.qty || 1); i++) all.push(add(c, false));
  });
  var isCommanderGame = commanders.length > 0;

  var g;
  function newGame() {
    g = {
      library: shuffle(all.slice()), hand: [], battlefield: [], graveyard: [], exile: [],
      command: commanders.slice(), tapped: {}, turn: 0, phase: "mulligan", mulligans: 0, picked: {},
      landTurn: 0, acted: false
    };
    draw(7);
  }
  function draw(n) {
    var got = [];
    for (var i = 0; i < n && g.library.length; i++) {
      var id = g.library.shift();
      g.hand.push(id);
      got.push(id);
    }
    return got;
  }
  function toBottom() {
    return Math.min(g.hand.length, Math.max(0, g.mulligans - (isCommanderGame && g.mulligans > 0 ? 1 : 0)));
  }
  function zoneOf(id) {
    var names = ["hand", "battlefield", "graveyard", "exile", "command", "library"];
    for (var i = 0; i < names.length; i++) if (g[names[i]].indexOf(id) >= 0) return names[i];
    return null;
  }
  function moveTo(id, zone, bottom) {
    var from = zoneOf(id);
    if (zone === "battlefield" && from !== "battlefield") {
      if (cards[id].card.land) g.landTurn = g.turn; else g.acted = true;
    }
    if (from) g[from].splice(g[from].indexOf(id), 1);
    delete g.tapped[id];
    if (zone === "library" && !bottom) g.library.unshift(id);
    else g[zone].push(id);
  }
  function nameOf(id) { return cards[id].card.name; }

  var live = $("#gf-live");
  function say(text) {
    live.textContent = "";
    setTimeout(function () { live.textContent = text; }, 30);
  }
  function cardButton(id, zone) {
    var c = cards[id], card = c.card;
    var b = el("button", "gf-card");
    b.type = "button";
    b.setAttribute("data-id", id);
    b.setAttribute("data-card", card.name);
    var label = card.name + (c.commander ? ", commander" : "");
    if (g.tapped[id]) { b.classList.add("tapped"); label += ", tapped"; }
    if (g.phase === "bottom" && zone === "hand") {
      b.setAttribute("aria-pressed", g.picked[id] ? "true" : "false");
      if (g.picked[id]) b.appendChild(el("span", "tag", "Bottom"));
    }
    b.setAttribute("aria-label", label);
    b.title = card.name;
    if (card.img) {
      var img = el("img");
      img.src = card.img;
      img.alt = "";
      img.loading = "lazy";
      img.decoding = "async";
      b.insertBefore(img, b.firstChild);
    } else {
      var ph = el("span", "ph");
      var nm = el("span", "nm", card.name);
      nm.style.textWrap = "wrap";
      ph.appendChild(nm);
      ph.appendChild(el("span", "ty", (card.type || "").replace(/ \u2014 /g, " \u2014\u00a0")));
      b.insertBefore(ph, b.firstChild);
    }
    return b;
  }
  function fill(zone, rows, empty) {
    var box = $("#gf-" + zone);
    if (!box) return;
    $$(".gf-row", box).forEach(function (r) { r.remove(); });
    var ids = rows.reduce(function (a, r) { return a.concat(r); }, []);
    $(".gf-n", box).textContent = String(ids.length);
    rows.forEach(function (row, i) {
      if (!row.length && i > 0) return;
      var r = el("div", "gf-row");
      if (!row.length) {
        var e = el("div", "ui-empty gf-empty");
        e.appendChild(el("p", "t", empty[0]));
        e.appendChild(el("p", "d", empty[1]));
        r.appendChild(e);
      }
      row.forEach(function (id) {
        var cell = el("span", "gf-c");
        cell.appendChild(cardButton(id, zone));
        if (window.MtgMenu && window.MtgMenu.kebab) cell.appendChild(window.MtgMenu.kebab("Menu for " + cards[id].card.name));
        r.appendChild(cell);
      });
      box.appendChild(r);
    });
  }
  function show(act, on) { var b = $(".gf-controls [data-act='" + act + "']"); if (b) b.hidden = !on; }
  function render(focusId) {
    var lands = g.battlefield.filter(function (id) { return cards[id].card.land; });
    var others = g.battlefield.filter(function (id) { return !cards[id].card.land; });
    fill("command", [g.command], ["No commander here", "Your commander comes back here when it leaves play."]);
    fill("battlefield", [others, lands], ["Nothing on the battlefield yet", "Play a card from your hand."]);
    fill("hand", [g.hand], ["No cards in hand", "Draw to add one."]);
    fill("graveyard", [g.graveyard], ["No cards in the graveyard", "Cards that die or are discarded go here."]);
    fill("exile", [g.exile], ["No cards in exile", "Exiled cards go here."]);
    var status = $("#gf-status");
    status.textContent = "";
    [g.turn ? "Turn " + g.turn : "Opening hand", "Library " + g.library.length].forEach(function (fact) {
      var span = document.createElement("span");
      span.textContent = fact;
      status.appendChild(span);
    });
    var hint = "";
    var picked = Object.keys(g.picked).length, need = toBottom();
    if (g.phase === "bottom") {
      hint = "Choose " + plural(need, "card") + " to put on the bottom of your library (" + picked + " chosen).";
    } else if (g.phase === "mulligan" && g.mulligans) {
      hint = "Mulligans so far: " + g.mulligans + "; keeping puts " + plural(need, "card") + " on the bottom.";
    } else if (g.phase === "play" && !g.library.length) {
      hint = "The library is empty.";
    }
    $("#gf-hint").textContent = hint;
    guideStep();
    show("keep", g.phase === "mulligan");
    show("mulligan", g.phase === "mulligan" && g.mulligans < 7);
    show("bottom", g.phase === "bottom");
    var bottomBtn = $(".gf-controls [data-act='bottom']");
    bottomBtn.textContent = "Put " + plural(need, "card") + " on the bottom";
    bottomBtn.disabled = picked !== need;
    show("draw", g.phase === "play");
    show("next", g.phase === "play");
    show("untap", g.phase === "play");
    $(".gf-controls [data-act='draw']").disabled = !g.library.length;
    if (focusId) {
      var node = $(".gf-card[data-id='" + focusId + "']");
      if (node) node.focus();
    }
  }

  function guideStep() {
    var steps = $$("#gf-guide .gf-steps li");
    if (!steps.length) return;
    var now;
    if (g.phase === "mulligan") now = "hand";
    else if (g.phase === "bottom") now = "bottom";
    else if (g.landTurn !== g.turn && g.turn < 3) now = "land";
    else if (!g.acted && g.turn < 3) now = "cast";
    else if (g.turn < 3) now = "next";
    else now = "again";
    var reached = false;
    steps.forEach(function (li) {
      var key = li.getAttribute("data-step");
      if (key === now) { li.setAttribute("aria-current", "step"); reached = true; li.classList.remove("done"); }
      else {
        li.removeAttribute("aria-current");
        li.classList.toggle("done", !reached && !(key === "bottom" && !g.mulligans));
      }
    });
  }
  var csrfInput = $("input[name=csrf]");
  function setGuide(hidden) {
    var panel = $("#gf-guide"), showBtn = $(".gf-controls [data-guide='show']");
    if (!panel || !showBtn) return;
    panel.hidden = hidden;
    showBtn.hidden = !hidden;
    (hidden ? showBtn : $("[data-guide='hide']", panel)).focus();
    say(hidden ? "Guide hidden. How to play shows it again." : "Guide shown.");
    if (!csrfInput) return;
    fetch("/goldfish/guide", {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfInput.value, Accept: "application/json" },
      body: JSON.stringify({ hidden: hidden })
    }).catch(function () {  });
  }
  var allBtn = $("#gf-guide .gf-allsteps"), stepList = $("#gf-steps");
  if (allBtn && stepList) {
    allBtn.addEventListener("click", function () {
      var all = !stepList.classList.contains("all");
      stepList.classList.toggle("all", all);
      allBtn.setAttribute("aria-expanded", all ? "true" : "false");
      allBtn.textContent = allBtn.getAttribute(all ? "data-current" : "data-all");
    });
  }
  $$("[data-guide]").forEach(function (b) {
    b.addEventListener("click", function () { setGuide(b.getAttribute("data-guide") === "hide"); });
  });

  function startTurn() {
    g.turn += 1;
    g.tapped = {};
    if (g.turn === 1) return [];
    return draw(1);
  }
  var actions = {
    keep: function () {
      if (toBottom() > 0) { g.phase = "bottom"; g.picked = {}; say("Choose " + plural(toBottom(), "card") + " to put on the bottom."); return; }
      g.phase = "play";
      startTurn();
      say("Kept " + plural(g.hand.length, "card") + ". Turn 1.");
    },
    mulligan: function () {
      g.library = shuffle(g.library.concat(g.hand));
      g.hand = [];
      g.mulligans += 1;
      draw(7);
      say("Mulligan " + g.mulligans + ": seven new cards.");
    },
    bottom: function () {
      var ids = g.hand.filter(function (id) { return g.picked[id]; });
      if (ids.length !== toBottom()) return;
      ids.forEach(function (id) { moveTo(id, "library", true); });
      g.picked = {};
      g.phase = "play";
      startTurn();
      say("Put " + plural(ids.length, "card") + " on the bottom; kept " + plural(g.hand.length, "card") + ". Turn 1.");
    },
    draw: function () {
      var got = draw(1);
      say(got.length ? "Drew " + nameOf(got[0]) + "." : "The library is empty.");
    },
    next: function () {
      var got = startTurn();
      say("Turn " + g.turn + ": everything untapped" + (got.length ? ", drew " + nameOf(got[0]) + "." : g.library.length ? "." : ", and the library is empty."));
    },
    untap: function () { g.tapped = {}; say("Everything untapped."); },
    reset: function () { newGame(); say("New game: shuffled and drew seven."); }
  };
  $$(".gf-controls [data-act]").forEach(function (b) {
    b.addEventListener("click", function () {
      actions[b.getAttribute("data-act")]();
      render(null);
      if (b.hidden || b.disabled) {
        var first = $(".gf-controls .btn-primary:not([hidden]):not([disabled])") || $(".gf-controls button:not([hidden]):not([disabled])");
        if (first) first.focus();
      }
    });
  });

  var ZONE_WORDS = { battlefield: "the battlefield", graveyard: "the graveyard", exile: "exile", hand: "your hand", command: "the command zone" };
  function afterViewer(fn) {
    var done = false;
    function run() { if (done) return; done = true; window.removeEventListener("popstate", onPop); fn(); }
    function onPop() { setTimeout(run, 0); }
    if (CardView) CardView.close();
    if ($(".cardview.open")) {
      window.addEventListener("popstate", onPop);
      setTimeout(run, 500);
    } else {
      run();
    }
  }
  function actionButton(label, fn) {
    var b = el("button", "btn", label);
    b.type = "button";
    b.addEventListener("click", function () { afterViewer(fn); });
    return b;
  }
  function moveFn(id, zone, bottom) {
    return function () {
      moveTo(id, zone, bottom);
      if (zone === "library") say(nameOf(id) + " put on the " + (bottom ? "bottom" : "top") + " of the library.");
      else say(nameOf(id) + " moved to " + ZONE_WORDS[zone] + ".");
      render(zone === "library" ? null : id);
      if (zone === "library") { var h = $("#gf-hand-h"); if (h) { h.tabIndex = -1; h.focus(); } }
    };
  }
  function actionList(id) {
    var zone = zoneOf(id), c = cards[id], acts = [];
    if (g.phase !== "play") return acts;
    if (zone === "battlefield") {
      acts.push({ label: g.tapped[id] ? "Untap" : "Tap", icon: "swap", fn: function () {
        if (g.tapped[id]) delete g.tapped[id]; else { g.tapped[id] = true; g.acted = true; }
        say(nameOf(id) + (g.tapped[id] ? " tapped." : " untapped."));
        render(id);
      } });
    } else {
      acts.push({ label: zone === "command" ? "Cast to the battlefield" : "Play to the battlefield", icon: "play", fn: moveFn(id, "battlefield") });
    }
    if (zone !== "hand") acts.push({ label: "Return to hand", icon: "undo", fn: moveFn(id, "hand") });
    if (zone !== "graveyard") acts.push({ label: "Put in the graveyard", icon: "trash", fn: moveFn(id, "graveyard") });
    if (zone !== "exile") acts.push({ label: "Exile", icon: "x", fn: moveFn(id, "exile") });
    if (c.commander && zone !== "command") acts.push({ label: "Return to the command zone", icon: "undo", fn: moveFn(id, "command") });
    if (zone === "hand") {
      acts.push({ label: "Put on top of the library", icon: "layers", fn: moveFn(id, "library", false) });
      acts.push({ label: "Put on the bottom of the library", icon: "layers", fn: moveFn(id, "library", true) });
    }
    return acts;
  }
  function cardActions(id) {
    return actionList(id).map(function (a) { return actionButton(a.label, a.fn); });
  }
  function openViewer(id) {
    if (!CardView) return;
    var card = cards[id].card;
    CardView.open({
      name: card.name, img: card.img || "", set: card.set || "", type: card.type || "",
      mana: card.mana || "", text: card.text || "", pt: card.pt || "", loyalty: card.loyalty || "",
      faces: card.faces || [], finish: card.finish || "", rarity: card.rarity || "",
      price: card.price === undefined ? "" : card.price, owned: !!card.owned, custom: !!card.custom
    }, cardActions(id));
  }
  var Menu = window.MtgMenu, CardMenu = window.MtgCardMenu;
  function watchOf(card) {
    if (!Menu.enabled()) return null;
    var fin = String(card.finish || "").toLowerCase();
    var what = { name: card.name, finish: fin === "foil" || fin === "etched" ? fin : "nonfoil" };
    return { watched: false, onWatch: function () { CardMenu.watch(what, { was: false }).catch(function () {}); } };
  }
  if (Menu && CardMenu) Menu.bind(document, {
    itemOf: function (n) {
      if (!n || !n.closest) return null;
      var card = n.closest(".gf-card[data-id]");
      if (card) return card;
      var cell = n.closest(".kebab") ? n.closest(".gf-c") : null;
      return cell ? $(".gf-card[data-id]", cell) : null;
    },
    button: ".gf-c .kebab",
    open: function (node, x, y) {
      var id = node.getAttribute("data-id");
      var before = actionList(id).map(function (a) { return Menu.item(a.label, a.icon, a.fn); });
      CardMenu.open({ name: nameOf(id), onOpen: function () { openViewer(id); }, collect: true, watch: watchOf(cards[id].card), before: before, focusBack: node }, x, y);
    }
  });
  document.addEventListener("click", function (e) {
    var node = e.target.closest ? e.target.closest(".gf-card[data-id]") : null;
    if (!node) return;
    var id = node.getAttribute("data-id");
    if (g.phase === "bottom") {
      if (zoneOf(id) !== "hand") return;
      if (g.picked[id]) delete g.picked[id];
      else if (Object.keys(g.picked).length < toBottom()) g.picked[id] = true;
      else { say("Already " + plural(toBottom(), "card") + " chosen; unselect one first."); return; }
      say(nameOf(id) + (g.picked[id] ? " goes on the bottom." : " stays in hand."));
      render(id);
      return;
    }
    openViewer(id);
  });

  newGame();
  render(null);
})();
