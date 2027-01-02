(function () {
  "use strict";
  var NO_CONNECTION = "No connection; nothing was changed.";
  var SIGNED_OUT = "You're signed out, so nothing was changed.";
  var UNREADABLE = "The gateway's answer could not be read. Reload the page to see whether the change was made.";
  var LOST = "The connection was lost before the gateway answered, so it is not known whether the change was made. Reload the page to see.";

  function signInHref() {
    return "/login?next=" + encodeURIComponent(location.pathname + location.search);
  }
  function signInLink(cls) {
    var a = document.createElement("a");
    a.className = cls || "btn btn-primary";
    a.href = signInHref();
    a.textContent = "Sign in";
    return a;
  }
  function signedOutError(what) {
    var out = new Error(what ? "You're signed out, so " + what + "." : SIGNED_OUT);
    out.signedOut = true;
    return out;
  }
  function noConnectionError(what) {
    var out = new Error(what ? "No connection; " + what + "." : NO_CONNECTION);
    out.noConnection = true;
    return out;
  }
  function changeSaid(what) {
    var made = /^(.+) (was|were) not (.+)$/.exec(what || "") || /^nothing (was|were) (.+)$/.exec(what || "");
    if (!made) return "the change was made";
    return made.length === 4 ? made[1] + " " + made[2] + " " + made[3] : "anything " + made[1] + " " + made[2];
  }
  function lostText(what) { return LOST.replace("the change was made", changeSaid(what)); }
  function unsentText(what) { return "No connection; it is not known whether " + changeSaid(what) + "."; }
  function unsentError(what) {
    var out = new Error(unsentText(what));
    out.noConnection = true;
    out.unsent = true;
    return out;
  }
  function signInText(what) { return "You're signed out, so it is not known whether " + changeSaid(what) + ". Sign in to see."; }
  function lostError(what, signIn) {
    var out = new Error(signIn ? signInText(what) : lostText(what));
    out.noConnection = true;
    out.lost = true;
    if (signIn) out.signIn = true;
    return out;
  }
  function offline() { return navigator.onLine === false; }
  function isSignedOut(r) {
    return !!r && (r.type === "opaqueredirect" || r.status === 401);
  }
  function send(href, o) {
    var headers = {};
    if (o.json !== false) headers.Accept = "application/json";
    if (typeof o.body === "string" && !o.form) headers["Content-Type"] = "application/json";
    if (o.form) headers["Content-Type"] = "application/x-www-form-urlencoded";
    if (o.csrf) headers["X-CSRF-Token"] = o.csrf;
    if (o.headers) Object.keys(o.headers).forEach(function (k) { headers[k] = o.headers[k]; });
    var init = {
      method: o.method || (o.body !== undefined ? "POST" : "GET"),
      body: o.body,
      headers: headers,
      credentials: "same-origin",
      redirect: "manual"
    };
    if (o.signal) init.signal = o.signal;
    if (o.cache) init.cache = o.cache;
    if (o.keepalive) init.keepalive = true;
    init.mtgShared = true;
    if (o.ownBusy) init.mtgOwnBusy = true;
    return fetch(href, init);
  }
  function json(href, opts) {
    var o = opts || {};
    var write = !o.reads && ["GET", "HEAD"].indexOf(String(o.method || (o.body !== undefined ? "POST" : "GET")).toUpperCase()) < 0;
    var unsent = offline();
    return send(href, o).then(function (r) {
      if (isSignedOut(r)) throw signedOutError(o.what);
      return r.json().then(function (d) {
        if (d && typeof d === "object") {
          d.status = r.status;
          if (write && !d.ok && d.error === "server_error") d.lost = true;
        }
        return d;
      }, function () {
        var out = new Error(o.reads && o.what ? "The gateway's answer could not be read; " + o.what + "." : UNREADABLE);
        out.status = r.status;
        out.server = true;
        out.lost = write;
        throw out;
      });
    }, function (err) {
      if (err && err.name === "AbortError") throw err;
      throw !write ? noConnectionError(o.what) : unsent ? unsentError(o.what) : lostError(o.what, err && err.signIn);
    });
  }
  function answer(href, opts) {
    return json(href, opts).then(function (d) {
      return d && typeof d === "object" ? d : { ok: false, status: 200, error: "server", message: UNREADABLE, server: true };
    }, function (err) {
      if (err && err.name === "AbortError") throw err;
      var d = { ok: false, status: err.status || 0, message: err.message };
      if (err.lost) d.lost = true;
      if (err.signIn) d.signIn = true;
      if (err.unsent) d.unsent = true;
      if (err.signedOut) { d.error = "signed_out"; d.signedOut = true; }
      else if (err.noConnection) { d.error = "no_connection"; d.noConnection = true; }
      else { d.error = "server"; d.server = true; }
      return d;
    });
  }
  var CHECK_AGAIN_MS = 1500, CHECK_TRIES = 4, SAVING_TRIES = 80, ANSWER_MS = 15000;
  function later(ms) { return new Promise(function (resolve) { setTimeout(resolve, ms); }); }
  function inTime(p) {
    return Promise.race([p, later(ANSWER_MS).then(function () { throw new Error("The gateway didn't answer in time."); })]);
  }
  function tries(ask, times) {
    var left = times === undefined ? CHECK_TRIES : times;
    return inTime(ask()).catch(function (err) {
      if (left <= 1 || (err && err.signedOut)) throw err;
      return later(CHECK_AGAIN_MS).then(function () { return tries(ask, left - 1); });
    });
  }
  function saveState(saveId, sentAt, tryAgain) {
    var left = tryAgain === undefined ? SAVING_TRIES : tryAgain;
    return tries(function () {
      return json("/api/v1/saves/" + saveId, { cache: "no-store" }).then(function (d) {
        if (!d.ok || !d.state) throw new Error(d.message || "The gateway could not be asked.");
        return d;
      });
    }).then(function (d) {
      if (d.state === "absent" && d.up_seconds * 1000 < Date.now() - sentAt) throw new Error("The gateway started again since.");
      if (d.state !== "saving") return d;
      if (left <= 1) throw new Error("The change is still being saved.");
      return later(CHECK_AGAIN_MS).then(function () { return saveState(saveId, sentAt, left - 1); });
    });
  }
  function outcome(saveId, sentAt) { return saveState(saveId, sentAt).then(function (d) { return d.state; }); }
  function problem(x, what) {
    var signedOut = !!x && (x.signedOut || x.status === 401 || x.error === "unauthenticated" || x.error === "signed_out");
    var text;
    if (signedOut) text = what ? "You're signed out, so " + what + "." : SIGNED_OUT;
    else if (x && x.lost && x.noConnection) text = x.signIn ? signInText(what) : lostText(what);
    else if (x && x.unsent && x.noConnection) text = unsentText(what);
    else if (x && x.noConnection) text = what ? "No connection; " + what + "." : NO_CONNECTION;
    else text = (x && x.message) || (what ? "That did not work; " + what + ". Try again." : "That did not work. Try again.");
    return { text: text, signedOut: signedOut, noConnection: !!(x && x.noConnection), actions: signedOut || (x && x.signIn) ? [signInLink()] : [] };
  }
  function signedOut(what) {
    var wrap = document.createElement("div");
    var p = document.createElement("p");
    p.className = "notice error";
    p.setAttribute("role", "alert");
    p.textContent = "You're signed out, so " + (what || "this") + " could not be read.";
    wrap.appendChild(p);
    wrap.appendChild(signInLink());
    return wrap;
  }
  function press(button, work) {
    if (!button) return typeof work === "function" ? work() : work;
    if (button.getAttribute("aria-busy") === "true") return null;
    button.setAttribute("aria-busy", "true");
    var wasDisabled = button.disabled;
    button.disabled = true;
    var done = function () { button.removeAttribute("aria-busy"); button.disabled = wasDisabled; };
    var p;
    try { p = typeof work === "function" ? work() : work; } catch (e) { done(); throw e; }
    return Promise.resolve(p).then(function (v) { done(); return v; }, function (e) { done(); throw e; });
  }
  var BUSY = "The gateway is busy right now. Nothing was changed; try again.";
  var BUSY_DOUBT = "The gateway is busy right now. It is not known whether your change was saved. Try again never saves it twice.";
  var nativeFetch = window.fetch;
  var held = [];
  var busyNote = null;
  function isBusy(r) {
    return !!r && r.status === 503 && !!r.headers && r.headers.get("X-MTG-Busy") === "1";
  }
  function abortError() {
    try { return new DOMException("The request was aborted.", "AbortError"); } catch (e) {
      var err = new Error("The request was aborted."); err.name = "AbortError"; return err;
    }
  }
  function busyText(r) {
    if (r.mtgDoubt) return Promise.resolve(BUSY_DOUBT);
    return r.clone().json().then(function (d) {
      return (d && typeof d.message === "string" && d.message) || BUSY;
    }, function () { return BUSY; });
  }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text) e.textContent = text;
    return e;
  }
  function showBusy(text) {
    if (!busyNote) {
      busyNote = el("div", "toast cards-toast error busy-toast");
      busyNote.setAttribute("role", "alert");
      busyNote.appendChild(el("span", "msg", text));
      var again = el("button", "btn", "Try again");
      again.type = "button";
      again.addEventListener("click", retryHeld);
      var acts = el("span", "acts");
      acts.appendChild(again);
      busyNote.appendChild(acts);
      var x = el("button", "close icon-only", "×");
      x.type = "button";
      x.setAttribute("aria-label", "Dismiss");
      x.addEventListener("click", dismissHeld);
      busyNote.appendChild(x);
      (document.body || document.documentElement).appendChild(busyNote);
    } else {
      busyNote.querySelector(".msg").textContent = text;
    }
  }
  function hideBusy() {
    if (busyNote) busyNote.remove();
    busyNote = null;
  }
  function release(entry) {
    var i = held.indexOf(entry);
    if (i >= 0) held.splice(i, 1);
    if (entry.signal && entry.onAbort) entry.signal.removeEventListener("abort", entry.onAbort);
    if (!held.length) hideBusy();
  }
  function park(entry, r) {
    entry.first = r;
    held.push(entry);
    busyText(r).then(function (text) { if (held.indexOf(entry) >= 0) showBusy(text); });
  }
  function resend(entry) {
    var p;
    try { p = entry.again(); } catch (e) { release(entry); entry.reject(e); return; }
    Promise.resolve(p).then(function (r) {
      if (isBusy(r)) { park(entry, r); return; }
      release(entry);
      entry.resolve(r);
    }, function (err) { release(entry); entry.reject(err); });
  }
  function retryHeld() {
    hideBusy();
    var waiting = held.slice();
    held = [];
    waiting.forEach(resend);
  }
  function dismissHeld() {
    var waiting = held.slice();
    held = [];
    hideBusy();
    waiting.forEach(function (entry) { release(entry); entry.resolve(entry.first); });
  }
  function hold(again, signal, r) {
    return new Promise(function (resolve, reject) {
      var entry = { again: again, resolve: resolve, reject: reject, first: r, signal: signal || null, onAbort: null };
      if (signal) {
        if (signal.aborted) { reject(abortError()); return; }
        entry.onAbort = function () { release(entry); reject(abortError()); };
        signal.addEventListener("abort", entry.onAbort);
      }
      park(entry, r);
    });
  }
  var sessionNote = null;
  var offlineNote = null;
  var probing = null;
  function sameOrigin(input) {
    try {
      var u = new URL(typeof input === "string" ? input : (input && input.url) || "", location.href);
      return u.origin === location.origin;
    } catch (e) { return false; }
  }
  function methodOf(input, init) {
    var m = (init && init.method) || (input && typeof input === "object" && input.method) || "GET";
    return String(m).toUpperCase();
  }
  function landedOnSignIn(r) {
    if (!r || !r.redirected || !r.url) return false;
    try {
      var path = new URL(r.url).pathname;
      return path === "/login" || path === "/signed-out" || path === "/logout";
    } catch (e) { return false; }
  }
  function note(cls, text, actions, onClose) {
    var n = el("div", "toast cards-toast error " + cls);
    n.setAttribute("role", "alert");
    n.appendChild(el("span", "msg", text));
    if (actions.length) {
      var acts = el("span", "acts");
      actions.forEach(function (a) { acts.appendChild(a); });
      n.appendChild(acts);
    }
    var x = el("button", "close icon-only", "×");
    x.type = "button";
    x.setAttribute("aria-label", "Dismiss");
    x.addEventListener("click", onClose);
    n.appendChild(x);
    (document.body || document.documentElement).appendChild(n);
    return n;
  }
  function hideOffline() {
    if (offlineNote) offlineNote.remove();
    offlineNote = null;
  }
  function showSignedOut() {
    hideOffline();
    if (sessionNote) return;
    sessionNote = note("session-toast", SIGNED_OUT, [signInLink("btn btn-primary")], function () {
      if (sessionNote) sessionNote.remove();
      sessionNote = null;
    });
  }
  function showOffline(unsent) {
    if (sessionNote || offlineNote) return;
    offlineNote = note("offline-toast", unsent ? unsentText() : LOST, [], hideOffline);
  }
  window.addEventListener("online", hideOffline);
  function noAnswer(write, unsent) {
    if (!probing) {
      probing = nativeFetch.call(window, "/api/v1/me", {
        credentials: "same-origin", redirect: "manual", cache: "no-store", headers: { Accept: "application/json" }
      }).then(function (r) {
        if (r.body && r.body.cancel) r.body.cancel().catch(function () {});
        return isSignedOut(r) ? "signed_out" : "answered";
      }, function () { return "offline"; });
      probing.then(function () { probing = null; }, function () { probing = null; });
    }
    probing.then(function (seen) {
      if (seen === "signed_out") showSignedOut();
      else if (seen === "offline" && write) showOffline(unsent);
    });
  }
  function watch(input, init, p) {
    if ((init && init.mtgShared) || !sameOrigin(input)) return p;
    var write = ["GET", "HEAD"].indexOf(methodOf(input, init)) < 0;
    var unsent = offline();
    return p.then(function (r) {
      if (isSignedOut(r) || landedOnSignIn(r)) showSignedOut();
      else if (r && r.status < 500) hideOffline();
      return r;
    }, function (err) {
      if (!(err && err.name === "AbortError")) noAnswer(write, unsent);
      throw err;
    });
  }
  var ONCE = /^\/(collection\/api\/|scan\/api\/sessions(\/|$)|decks\/api\/(folders|(folders|decks)\/[^/]+\/(rename|move|delete)|folders\/backup\/[^/]+\/top)$)/, ANSWERED = "X-MTG-Answered", AGAIN_MS = [1000, 2500];
  var unanswered = [];
  function onceKey(input, init) {
    if (["POST", "DELETE"].indexOf(methodOf(input, init)) < 0 || !init || init.headers instanceof window.Headers || !sameOrigin(input)) return "";
    var u = new URL(typeof input === "string" ? input : input.url || String(input), location.href);
    return ONCE.test(u.pathname) && (init.body === undefined || typeof init.body === "string") ? methodOf(input, init) + " " + u.href + " " + (init.body || "") : "";
  }
  function isAnswer(r) {
    var said = !!r.headers.get(ANSWERED);
    if (r.status === 204) return Promise.resolve(true);
    if (!isJson(r)) return Promise.resolve(false);
    if (!said && ([401, 403, 429].indexOf(r.status) >= 0 || r.status >= 500)) return Promise.resolve(false);
    return r.clone().json().then(function () { return true; }, function () { return false; });
  }
  function isJson(r) { return /json/.test(r.headers.get("Content-Type") || ""); }
  function mayHaveRun(r) {
    return r.ok ? isJson(r) : r.status >= 500;
  }
  var SAVED_BEFORE = "One of your presses already saved this, so it is saved once, not twice. Press again if you want it a second time.";
  function savedBefore() {
    return new Response(JSON.stringify({ ok: false, error: "saved_before", message: SAVED_BEFORE }), {
      status: 409, headers: { "Content-Type": "application/json", "X-MTG-Answered": "again" }
    });
  }
  function refusedBefore(r) {
    return r.clone().json().then(function (d) {
      return !!d && d.ok === false && ["accepted", "server_error"].indexOf(d.error) < 0 && !d.may_have_changed;
    }, function () { return false; });
  }
  function sendOnce(input, init, key, sameWish) {
    var own = init.headers && init.headers["X-Save-Id"], tries = 0, unsent = offline();
    var waiting = unanswered.filter(function (w) { return own ? w.id === own : w.key === key; })[0];
    var wish = waiting || { id: own || saveId(), key: key, at: Date.now() - (Number((init.headers || {})["X-Save-Sent-Ago"]) || 0), doubt: false };
    unanswered = unanswered.filter(function (w) { return w !== wish; });
    if (waiting && (waiting.doubt || waiting.unsent) && !own && !sameWish) wish.pressedAgain = true;
    function go() {
      var headers = Object.assign({}, init.headers, { "X-Save-Id": wish.id });
      if (wish.doubt) headers["X-Save-Sent-Ago"] = String(Date.now() - wish.at);
      return nativeFetch.call(window, input, Object.assign({}, init, { headers: headers })).then(function (r) {
        if (isBusy(r)) { keep(); r.mtgDoubt = wish.doubt; return r; }
        return isAnswer(r).then(function (answered) {
          if (answered) {
            if (!wish.pressedAgain || r.headers.get(ANSWERED) !== "again") return r;
            if (r.ok) return savedBefore();
            return refusedBefore(r).then(function (refused) {
              if (!refused) return r;
              wish = { id: saveId(), key: key, at: Date.now(), doubt: false };
              return go();
            });
          }
          if (mayHaveRun(r)) return lost(function () { if (!r.ok && isJson(r)) throw new TypeError("no answer"); return r; });
          if (!wish.doubt && !wish.unsent) {
            if (r.status && !isSignedOut(r) && !landedOnSignIn(r) && !isJson(r)) { wish.doubt = true; keep(); }
            return r;
          }
          keep();
          var none = new TypeError("no answer");
          none.signIn = isSignedOut(r) || landedOnSignIn(r);
          throw none;
        });
      }, function (err) {
        if (err && err.name === "AbortError") { wish.doubt = true; keep(); throw err; }
        if (unsent && !wish.doubt) { wish.unsent = true; keep(); throw err; }
        return lost(function () { throw err; });
      });
    }
    function keep() { unanswered.push(wish); }
    function lost(give) {
      wish.doubt = true;
      if (tries >= AGAIN_MS.length) { keep(); return give(); }
      return later(AGAIN_MS[tries++]).then(go);
    }
    if (unsent) tries = AGAIN_MS.length;
    return go();
  }
  function tellAnswered(input, init, r) {
    if (!r || !r.headers || !r.headers.get(ANSWERED)) return r;
    var u = new URL(typeof input === "string" ? input : input.url || String(input), location.href);
    document.dispatchEvent(new CustomEvent("mtg-answered", { detail: { path: u.pathname, body: init.body } }));
    return r;
  }
  function numbered(input, init) {
    if (methodOf(input, init) !== "POST" || !init || !sameOrigin(input) || init.headers instanceof window.Headers) return init;
    var headers = init.headers || {};
    if (headers["X-Save-Id"]) return init;
    return Object.assign({}, init, { headers: Object.assign({ "X-Save-Id": saveId() }, headers) });
  }
  function saveId() {
    var bytes = new Uint8Array(16);
    window.crypto.getRandomValues(bytes);
    return Array.prototype.map.call(bytes, function (b) { return (b + 256).toString(16).slice(1); }).join("");
  }
  function busyFetch(input, init) {
    var once = onceKey(input, init);
    if (!once) init = numbered(input, init);
    var sent = false;
    var again = function () { var same = sent; sent = true; return once ? sendOnce(input, init, once, same) : nativeFetch.call(window, input, init); };
    var signal = init && init.signal;
    return watch(input, init, again().then(function (r) { return isBusy(r) && !(init && init.mtgOwnBusy) ? hold(again, signal, r) : r; }).then(function (r) {
      if (r && r.mtgDoubt) throw new TypeError("no answer");
      return once ? tellAnswered(input, init, r) : r;
    }));
  }
  if (typeof nativeFetch === "function") window.fetch = busyFetch;

  window.MtgFetch = {
    json: json, answer: answer, problem: problem, signedOut: signedOut, signInLink: signInLink, signInHref: signInHref,
    isSignedOut: isSignedOut, signedOutError: signedOutError, noConnectionError: noConnectionError,
    NO_CONNECTION: NO_CONNECTION, SIGNED_OUT: SIGNED_OUT, UNREADABLE: UNREADABLE, LOST: LOST, BUSY: BUSY,
    saveId: saveId, saveState: saveState, outcome: outcome, tries: tries,
    press: press, isBusy: isBusy, retryBusy: retryHeld, dismissBusy: dismissHeld
  };
})();
