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

  function socialRequest(method, url, body) {
    return window.MtgFetch.answer(url, { method: method, body: body === undefined ? undefined : JSON.stringify(body), csrf: CSRF });
  }
  function socialProblem(d, what) {
    var frag = document.createDocumentFragment();
    if (d && (d.error === "not_linked" || d.error === "auth")) {
      var a = el("a", "", "Link your Archidekt account");
      a.href = "/account/details/archidekt";
      frag.appendChild(a);
      frag.appendChild(document.createTextNode(" to like, bookmark, follow or comment."));
      return frag;
    }
    var pr = window.MtgFetch.problem(d, d && (d.noConnection || d.signedOut) ? what : null);
    frag.appendChild(document.createTextNode(pr.text));
    pr.actions.forEach(function (b) { b.className = "btn small"; frag.appendChild(document.createTextNode(" ")); frag.appendChild(b); });
    return frag;
  }
  function unsure(what) { return window.MtgFetch.problem({ lost: true, noConnection: true }, what).text; }
  function focusBack(to) {
    var held = document.activeElement;
    if (to && to.isConnected && (!held || held === document.body)) to.focus({ preventScroll: true });
  }
  function confirmChip(btn, question, yesLabel, onYes) {
    var old = btn.parentNode.querySelector(".confirm");
    if (old) old.dismiss();
    var chip = el("span", "confirm");
    chip.setAttribute("role", "group");
    chip.setAttribute("aria-label", question);
    chip.appendChild(el("span", "", question));
    var yes = el("button", "btn-primary", yesLabel);
    yes.type = "button";
    var no = el("button", "", "No");
    no.type = "button";
    chip.appendChild(yes);
    chip.appendChild(no);
    var show = function (on) { btn.hidden = !on; btn.style.display = on ? "" : "none"; };
    show(false);
    btn.parentNode.insertBefore(chip, btn.nextSibling);
    var restore = function () { chip.remove(); show(true); btn.focus(); };
    chip.dismiss = function () { chip.remove(); show(true); };
    no.addEventListener("click", restore);
    chip.addEventListener("keydown", function (e) { if (e.key === "Escape") restore(); });
    yes.addEventListener("click", function () { chip.remove(); show(true); onYes(); });
    yes.focus();
  }
  var social = $(".banner .social");
  if (social) {
    var noteEl = null;
    var note = function (content) {
      if (noteEl) noteEl.remove();
      noteEl = el("p", "note");
      if (typeof content === "string") noteEl.textContent = content; else noteEl.appendChild(content);
      social.appendChild(noteEl);
    };
    var deck = social.getAttribute("data-deck");
    var setLabel = function (btn, text) { var sp = btn.querySelector("span"); if (sp) sp.textContent = text; };
    var busy = function (btn, on) { btn.disabled = on; if (!on) focusBack(btn); };
    var likeBtn = $("[data-social=vote]", social);
    if (likeBtn) {
      likeBtn.addEventListener("click", function () {
        var liked = likeBtn.getAttribute("data-state") === "1";
        var down = likeBtn.getAttribute("data-state") === "2";
        var ask = down ? "Remove your down vote?" : liked ? "Remove your like?" : "Like this deck on Archidekt?";
        confirmChip(likeBtn, ask, down ? "Remove vote" : liked ? "Remove" : "Like", function () {
          busy(likeBtn, true);
          socialRequest("POST", "/social/api/decks/" + encodeURIComponent(deck) + "/vote", { vote: liked || down ? "none" : "up" }).then(function (d) {
            busy(likeBtn, false);
            if (!d.ok) { note(socialProblem(d, down ? "your vote was not changed" : "the like was not changed")); return; }
            likeBtn.setAttribute("data-state", String(d.vote));
            likeBtn.classList.toggle("on", d.vote === 1);
            likeBtn.setAttribute("aria-pressed", d.vote === 1 ? "true" : "false");
            $(".n", likeBtn).textContent = d.points;
            $(".n", likeBtn).hidden = !d.points;
            setLabel(likeBtn, d.vote === 1 ? "Liked" : d.vote === 2 ? "Voted down" : "Like");
            if (noteEl) noteEl.remove();
          }).catch(function () { busy(likeBtn, false); note(unsure(down ? "your vote was not changed" : "the like was not changed")); });
        });
      });
    }
    var markBtn = $("[data-social=bookmark]", social);
    if (markBtn) {
      markBtn.addEventListener("click", function () {
        var on = markBtn.getAttribute("data-state") === "1";
        confirmChip(markBtn, on ? "Remove the bookmark?" : "Bookmark this deck on Archidekt?", on ? "Remove" : "Bookmark", function () {
          busy(markBtn, true);
          socialRequest("POST", "/social/api/decks/" + encodeURIComponent(deck) + "/bookmark", { on: !on }).then(function (d) {
            busy(markBtn, false);
            if (!d.ok) { note(socialProblem(d, "the bookmark was not changed")); return; }
            markBtn.setAttribute("data-state", d.bookmarked ? "1" : "0");
            markBtn.classList.toggle("on", d.bookmarked);
            markBtn.setAttribute("aria-pressed", d.bookmarked ? "true" : "false");
            setLabel(markBtn, d.bookmarked ? "Bookmarked" : "Bookmark");
            if (noteEl) noteEl.remove();
          }).catch(function () { busy(markBtn, false); note(unsure("the bookmark was not changed")); });
        });
      });
    }
  }
  $$("[data-social=follow]").forEach(function (btn) {
    var user = btn.getAttribute("data-user");
    var name = btn.getAttribute("data-name") || "this user";
    var short = btn.hasAttribute("data-short");
    var holder = btn.closest(".social") || btn.parentNode;
    var live = holder.querySelector(".note[role=status]");
    if (!live) {
      live = el("p", "note");
      live.setAttribute("role", "status");
      live.style.margin = "0";
      holder.appendChild(live);
    }
    var say = function (content) {
      live.textContent = "";
      live.style.margin = "";
      if (typeof content === "string") live.textContent = content; else live.appendChild(content);
    };
    var hush = function () { live.textContent = ""; live.style.margin = "0"; };
    var paint = function (following) {
      btn.setAttribute("data-state", following ? "1" : "0");
      btn.classList.toggle("on", following);
      btn.setAttribute("aria-pressed", following ? "true" : "false");
      var sp = btn.querySelector("span"), word = following ? "Following" : "Follow";
      if (sp) {
        sp.textContent = short ? word : word + " ";
        if (!short) {
          name.split("_").forEach(function (part, i) {
            if (i) sp.append("_", document.createElement("wbr"));
            sp.append(part);
          });
        }
      }
      if (short) btn.setAttribute("aria-label", word + " " + name);
    };
    var extra = null, pressed = false;
    var send = function (b, on) {
      pressed = true;
      b.disabled = true;
      socialRequest("POST", "/social/api/users/" + encodeURIComponent(user) + "/follow", { on: on }).then(function (d) {
        b.disabled = false;
        if (!d.ok) { say(socialProblem(d, "the follow was not changed")); focusBack(b); askAgain(!!d.lost); return; }
        if (extra) { extra.remove(); extra = null; }
        paint(d.following);
        hush();
        focusBack(btn);
      }).catch(function () { b.disabled = false; focusBack(b); say(unsure("the follow was not changed")); askAgain(true); });
    };
    var followState = function () { return socialRequest("GET", "/social/api/users/" + encodeURIComponent(user) + "/follow"); };
    var askAgain = function (lost) {
      pressed = false;
      followState().then(function (d) {
        if (!d.ok || d.self || d.unknown || pressed) return;
        var held = !!extra && extra.contains(document.activeElement);
        if (extra) { extra.remove(); extra = null; }
        paint(d.following);
        if (lost) hush();
        if (held) focusBack(btn);
      }).catch(function () {});
    };
    followState().then(function (d) {
      if (d.ok && d.self) { btn.hidden = true; return; }
      if (!d.ok || pressed) return;
      paint(d.following);
      if (d.unknown && !extra) {
        extra = el("button", btn.className.replace(/\bon\b/, "").trim(), "");
        extra.type = "button";
        extra.setAttribute("data-social", "unfollow");
        extra.appendChild(el("span", "", short ? "Unfollow" : "Unfollow " + name));
        if (short) extra.setAttribute("aria-label", "Unfollow " + name);
        if (btn.disabled) {
          extra.disabled = true;
          ["title", "aria-describedby"].forEach(function (k) {
            if (btn.hasAttribute(k)) extra.setAttribute(k, btn.getAttribute(k));
          });
        }
        btn.parentNode.insertBefore(extra, btn.nextSibling);
        extra.addEventListener("click", function () {
          confirmChip(extra, "Stop following “" + name + "”?", "Unfollow", function () { send(extra, false); });
        });
        say("We could not check whether you follow “" + name + "”.");
      }
    }).catch(function () {});
    btn.addEventListener("click", function () {
      var on = btn.getAttribute("data-state") === "1";
      confirmChip(btn, on ? "Stop following “" + name + "”?" : "Follow “" + name + "” on Archidekt?", on ? "Unfollow" : "Follow", function () {
        send(btn, !on);
      });
    });
  });
  var commentsPanel = $("#comments");
  if (commentsPanel) {
    var thread = $(".thread", commentsPanel);
    var countEl = $("[data-count]", commentsPanel);
    var canWrite = commentsPanel.getAttribute("data-writes") !== "off";
    var replies = commentsPanel.hasAttribute("data-forum");
    var noneYet = function () {
      var box = el("div", "ui-empty");
      if (commentsPanel.hasAttribute("data-closed")) {
        box.appendChild(el("p", "t", "No replies"));
        box.appendChild(el("p", "d", "This thread is closed, so none can be added."));
        return box;
      }
      box.appendChild(el("p", "t", replies ? "No replies yet" : "No comments yet"));
      box.appendChild(el("p", "d", canWrite && form ? "Be the first to write one. The same thread is on Archidekt." : replies ? "The same thread is on Archidekt; replies there appear here." : "The same thread is on Archidekt; comments there appear here."));
      return box;
    };
    var showCount = function (n) { if (countEl) countEl.textContent = n ? String(n) : ""; };
    var form = $("form.newcomment", commentsPanel);
    var textarea = form ? $("textarea", form) : null;
    var replyTo = form ? $(".replyto", form) : null;
    var parentId = null, parentPage = 1;
    var me = null;
    var deckUrl = "/social/api/decks/" + encodeURIComponent(commentsPanel.getAttribute("data-deck")) + "/comments";
    var when = function (iso) {
      var t = el("time", "ui-when");
      t.setAttribute("datetime", iso || "");
      t.setAttribute("data-fmt", "rel");
      var T = window.MtgText, d = new Date(iso);
      if (T && T.rel) { t.textContent = T.rel(iso); t.title = T.when(iso); }
      else t.textContent = isNaN(d) ? "" : d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
      return t;
    };
    var aim = function (id, name, pg) {
      parentId = id || null; parentPage = pg || 1;
      replyTo.hidden = !id;
      replyTo.textContent = "";
      if (form.__draft) {
        form.__draft.more = id ? { to: id, name: name || "", page: parentPage } : null;
        if (textarea.value) form.__draft.save();
      }
      if (!id) return;
      replyTo.appendChild(document.createTextNode("Replying to " + (name || "this comment") + " "));
      var cancel = el("button", "", "Cancel");
      cancel.type = "button";
      cancel.addEventListener("click", function () { aim(null); textarea.focus(); });
      replyTo.appendChild(cancel);
    };
    var replyingTo = function (id, name, pg) {
      if (!form) return;
      aim(id, name, pg);
      textarea.focus();
    };
    var read = false, further = false;
    var targetGone = function (deleted) {
      if (!form || !read || !parentId) return;
      var there = $(".cmt[data-id='" + parentId + "']", thread);
      if (there) {
        var pg = Number(there.getAttribute("data-page"));
        if (pg === parentPage) return;
        parentPage = pg;
        if (form.__draft && form.__draft.more) {
          form.__draft.more.page = pg;
          if (textarea.value) form.__draft.save();
        }
        return;
      }
      if (further && !deleted) return;
      aim(null);
      replyTo.hidden = false;
      replyTo.textContent = replies ? "The reply you were answering is gone. Your text would be posted as a new reply."
        : "The comment you were answering is gone. Your text would be posted as a new comment.";
    };
    var aimAgain = function () {
      var kept = form.__draft && form.__draft.more;
      if (kept && kept.to) aim(kept.to, kept.name, kept.page); else aim(null);
      targetGone();
    };
    if (form) {
      form.addEventListener("mtg:draft-back", aimAgain);
      if (form.__draft && form.__draft.more) aimAgain();
    }
    var render = function (c, pg) {
      pg = pg || 1;
      var box = el("article", "cmt");
      box.setAttribute("data-id", c.id);
      box.id = "c" + c.id;
      box.tabIndex = 0;
      box.setAttribute("data-owner", c.owner.username || "");
      box.setAttribute("data-page", String(pg));
      var who = el("div", "who");
      var b = el("b", "", c.owner.username || "someone");
      who.appendChild(b);
      who.appendChild(document.createTextNode(" · "));
      who.appendChild(when(c.created_at));
      if (c.edited_at) who.appendChild(document.createTextNode(" · edited"));
      var pts = el("span", "pts");
      var pointsText = function () { var n = c.points || 0; return n + (n === 1 || n === -1 ? " point" : " points"); };
      var showPoints = function () { pts.textContent = pointsText(); };
      showPoints();
      if (window.MtgMenu && canWrite) {
        var kb = window.MtgMenu.kebab("Menu for " + (c.owner.username || "this") + "'s comment");
        who.appendChild(kb);
      }
      box.appendChild(who);
      var p = el("p", "", c.text);
      box.appendChild(p);
      var acts = el("div", "acts");
      var does = { reply: null, up: null, down: null, edit: null, del: null, own: !!(me !== null && c.owner && c.owner.id === me) };
      box.__cmt = { c: c, pg: pg, does: does };
      if (canWrite && me !== null && c.id && !(c.owner && c.owner.id === me)) {
        var btn = el("button", "btn-ghost vote");
        btn.type = "button";
        if (window.MtgMenu) btn.appendChild(window.MtgMenu.icon("vote-up")); else btn.appendChild(document.createTextNode("▲ "));
        var count = el("span", "n", String(c.points || 0));
        btn.appendChild(count);
        var mine = function () { return c.user_vote === 1; };
        var label = function () {
          count.textContent = String(c.points || 0);
          btn.setAttribute("aria-pressed", mine() ? "true" : "false");
          btn.setAttribute("aria-label", (mine() ? "Take back your vote" : "Vote up") + " (" + pointsText() + "): comment by " + (c.owner.username || "someone"));
          btn.title = mine() ? "You voted this up" : "Vote up";
        };
        label();
        var cast = function (want, question, yesLabel) {
          confirmChip(btn, question, yesLabel, function () {
            btn.disabled = true;
            socialRequest("POST", deckUrl + "/" + encodeURIComponent(c.id) + "/vote", { vote: want, page: pg }).then(function (d) {
              btn.disabled = false;
              focusBack(btn);
              if (!d.ok) { var n = el("p", "notice error"); n.appendChild(socialProblem(d, "the vote was not sent")); acts.appendChild(n); setTimeout(function () { n.remove(); }, 8000); return; }
              c.user_vote = d.vote; c.points = d.points;
              showPoints();
              label();
            }).catch(function () {
              btn.disabled = false;
              focusBack(btn);
              var n = el("p", "notice error", unsure("the vote was not sent")); n.setAttribute("role", "alert");
              acts.appendChild(n); setTimeout(function () { n.remove(); }, 8000);
            });
          });
        };
        btn.addEventListener("click", function () {
          if (mine()) cast("none", "Take back your vote?", "Take back"); else cast("up", "Vote this comment up on Archidekt?", "Vote");
        });
        btn.relabel = label;
        does.up = btn;
        does.down = function () {
          if (c.user_vote === 2) cast("none", "Take back your vote?", "Take back"); else cast("down", "Vote this comment down on Archidekt?", "Vote");
        };
        acts.appendChild(btn);
      } else {
        acts.appendChild(pts);
      }
      var reply = el("button", "btn-ghost", "Reply");
      reply.type = "button";
      reply.setAttribute("aria-label", "Reply to " + (c.owner.username || "this comment"));
      reply.addEventListener("click", function () { replyingTo(c.id, c.owner.username, pg); });
      if (canWrite) { acts.appendChild(reply); does.reply = reply; }
      if (canWrite && me !== null && c.owner && c.owner.id === me) {
        var toMenu = function () { var k = $(".kebab", who); if (k) k.focus(); };
        var edit = el("button", "btn-ghost", "Edit");
        edit.type = "button";
        edit.setAttribute("aria-label", "Edit your comment");
        edit.addEventListener("click", function () {
          if ($("form.editcomment", box)) return;
          var f = el("form", "editcomment");
          var ta = document.createElement("textarea");
          ta.value = c.text; ta.rows = 3; ta.maxLength = 2000; ta.setAttribute("aria-label", "Edit your comment");
          var save = el("button", "btn-primary", "Save");
          var cancel = el("button", "", "Cancel"); cancel.type = "button";
          var note = el("span", "muted small", "");
          note.setAttribute("role", "status");
          f.appendChild(ta); f.appendChild(save); f.appendChild(cancel); f.appendChild(note);
          cancel.addEventListener("click", function () { f.remove(); p.hidden = false; toMenu(); });
          f.addEventListener("submit", function (ev) {
            ev.preventDefault();
            var text = ta.value.trim();
            if (!text) { note.textContent = "The comment is empty: write it first."; ta.focus(); return; }
            note.textContent = "";
            confirmChip(save, "Change your public comment on Archidekt?", "Change", function () {
              text = ta.value.trim();
              if (!text) { note.textContent = "The comment is empty: write it first."; ta.focus(); return; }
              ta.readOnly = true; save.disabled = true; cancel.disabled = true; note.textContent = "Saving…";
              socialRequest("PATCH", deckUrl + "/" + encodeURIComponent(c.id), { text: text, page: pg }).then(function (d) {
                if (!d.ok) { ta.readOnly = false; save.disabled = false; cancel.disabled = false; note.textContent = ""; note.appendChild(socialProblem(d, "the comment was not changed")); return; }
                c.text = d.comment.text; p.textContent = c.text; p.hidden = false; f.remove(); focusBack($(".kebab", who));
                if (!/edited/.test(who.textContent)) who.appendChild(document.createTextNode(" · edited"));
              }).catch(function () { ta.readOnly = false; save.disabled = false; cancel.disabled = false; note.textContent = unsure("the comment was not changed"); });
            });
          });
          p.hidden = true;
          box.insertBefore(f, acts);
          ta.focus();
        });
        does.edit = edit;
        var del = el("button", "btn-ghost del", "Delete");
        del.type = "button";
        del.setAttribute("aria-label", "Delete your comment");
        del.addEventListener("click", function () {
          if ($(".confirmbar", box)) return;
          var bar = el("div", "confirmbar notice warn");
          bar.setAttribute("role", "alertdialog");
          bar.setAttribute("aria-label", "Delete this comment on Archidekt?");
          bar.addEventListener("keydown", function (e) { if (e.key === "Escape") { bar.remove(); toMenu(); } });
          bar.appendChild(document.createTextNode("Delete this comment on Archidekt? "));
          var yes = el("button", "btn-danger", "Delete"); yes.type = "button";
          var no = el("button", "", "Keep"); no.type = "button";
          var pair = el("span", "acts");
          pair.appendChild(no); pair.appendChild(yes);
          bar.appendChild(pair);
          no.addEventListener("click", function () { bar.remove(); toMenu(); });
          yes.addEventListener("click", function () {
            yes.disabled = true;
            socialRequest("DELETE", deckUrl + "/" + encodeURIComponent(c.id) + "?page=" + pg).then(function (d) {
              if (!d.ok) { yes.disabled = false; bar.textContent = ""; bar.appendChild(socialProblem(d, "the comment was not deleted")); bar.appendChild(no); focusBack(no); return; }
              var beside = [box.nextElementSibling, box.previousElementSibling, box.parentNode.closest(".cmt"), textarea];
              var aimed = !!parentId && (String(c.id) === String(parentId) || !!$(".cmt[data-id='" + parentId + "']", box));
              box.remove();
              showCount(d.count);
              if (!$(".cmt", thread)) thread.appendChild(noneYet());
              focusBack(beside.filter(function (x) { return x && x.matches(".cmt, textarea"); })[0]);
              targetGone(aimed);
            }).catch(function () { bar.textContent = unsure("the comment was not deleted") + " "; bar.appendChild(no); focusBack(no); });
          });
          box.insertBefore(bar, acts.nextSibling);
          if (window.MtgBox) window.MtgBox.keepOrder(pair);
          yes.focus();
        });
        does.del = del;
      }
      box.appendChild(acts);
      if (c.replies && c.replies.length) {
        var kids = el("div", "replies");
        c.replies.forEach(function (k) { kids.appendChild(render(k, pg)); });
        box.appendChild(kids);
      }
      return box;
    };
    var loaded = false;
    var failed = function (message) {
      loaded = false;
      thread.textContent = "";
      var p = el("p", "notice error");
      p.setAttribute("role", "alert");
      p.appendChild(document.createTextNode(message + " "));
      var retry = el("button", "btn mini-inline", "Try again");
      retry.type = "button";
      retry.addEventListener("click", load);
      p.appendChild(retry);
      thread.appendChild(p);
    };
    var load = function () {
      if (loaded) return;
      loaded = true;
      thread.textContent = "";
      var loading = el("p", "muted", "Loading comments…");
      loading.setAttribute("role", "status");
      thread.appendChild(loading);
      socialRequest("GET", thread.getAttribute("data-src")).then(show)
        .catch(function () { failed("The comments could not be loaded: no connection."); });
    };
    var show = function (d) {
      if (!d.ok) {
        if (d.error === "not_linked" || d.error === "auth") { thread.textContent = ""; var p = el("p", "muted"); p.appendChild(socialProblem(d)); thread.appendChild(p); return; }
        failed(d.message || "The comments could not be loaded.");
        return;
      }
      thread.textContent = "";
      me = typeof d.me === "number" ? d.me : null;
      showCount(d.count);
      d.comments.forEach(function (c) { thread.appendChild(render(c, 1)); });
      read = true;
      further = !!d.has_more;
      targetGone();
      if (!d.comments.length) { thread.appendChild(noneYet()); return; }
      if (d.has_more) showMore(2);
    };
    var showMore = function (pg) {
      var wrap = el("p", "more-comments");
      var btn = el("button", "disc", "Show more comments");
      btn.type = "button";
      wrap.appendChild(btn);
      thread.appendChild(wrap);
      btn.addEventListener("click", function () {
        btn.disabled = true;
        btn.textContent = "Loading more comments…";
        $$("span", wrap).forEach(function (n) { n.remove(); });
        var src = thread.getAttribute("data-src");
        socialRequest("GET", src + (src.indexOf("?") < 0 ? "?" : "&") + "page=" + pg).then(function (d) {
          if (!d.ok) {
            btn.disabled = false; btn.textContent = "Show more comments";
            var n = el("span", "muted small"); n.appendChild(document.createTextNode(" ")); n.appendChild(socialProblem(d));
            wrap.appendChild(n);
            return;
          }
          var seen = {};
          $$(".cmt", thread).forEach(function (x) { seen[x.getAttribute("data-id")] = true; });
          wrap.remove();
          d.comments.forEach(function (c) { if (!seen[String(c.id)]) thread.appendChild(render(c, pg)); });
          $$(".cmt[data-loose]", thread).forEach(function (x) {
            if ($$(".cmt[data-id='" + x.getAttribute("data-id") + "']", thread).length > 1) x.remove();
          });
          further = !!d.has_more;
          targetGone();
          if (d.has_more) showMore(pg + 1);
        }).catch(function () {
          btn.disabled = false; btn.textContent = "Show more comments";
          var n = el("span", "muted small", " No connection; try again.");
          wrap.appendChild(n);
        });
      });
    };
    var pre = $("script[type='application/json']", commentsPanel);
    if (pre) {
      var given = null;
      try { given = JSON.parse(pre.textContent); } catch (err) { given = null; }
      pre.remove();
      if (given && given.comments) { loaded = true; show({ ok: true, root: given.root, count: given.count, comments: given.comments, page: given.page, has_more: given.has_more, me: given.me }); }
    }
    if ("IntersectionObserver" in window) {
      var io = new IntersectionObserver(function (entries) {
        if (entries.some(function (e) { return e.isIntersecting; })) { load(); io.disconnect(); }
      }, { rootMargin: "200px" });
      io.observe(commentsPanel);
    } else { load(); }
    $$("[data-social=comments]").forEach(function (a) { a.addEventListener("click", load); });

    var Menu = window.MtgMenu, Box = window.MtgBox;
    var isForum = commentsPanel.hasAttribute("data-forum");
    var reportBox = document.getElementById("reportcomment");
    var openReport = function (id, who, pg, back, post) {
      if (!reportBox || !Box) return;
      var set = function (name, value) { var i = reportBox.querySelector("[name='" + name + "']"); if (i) i.value = value; };
      set("comment_id", String(id)); set("page", String(pg || 1)); set("who", who || "");
      var t = reportBox.getAttribute("data-t"), h = reportBox.querySelector(".bh h2");
      if (t && h) h.textContent = (post ? t.replace("comment", "post") : t).replace("{name}", who || "this");
      var n = reportBox.querySelector(".boxnote"); if (n) { n.hidden = true; n.textContent = ""; }
      var ta = reportBox.querySelector("textarea"); if (ta) ta.value = "";
      var form = reportBox.querySelector("form[data-draft]"), Draft = window.MtgDraft;
      if (form && Draft) Draft.keep(form, form.getAttribute("data-draft").split("#")[0] + "#" + id);
      Box.openElement(reportBox, { returnFocus: back || null });
    };
    var commentLink = function (id) { return location.origin + location.pathname + "#c" + id; };
    var menuFor = function (box, x, y) {
      if (!Menu || !box.__cmt) return;
      var c = box.__cmt.c, does = box.__cmt.does, pg = box.__cmt.pg;
      var who = c.owner.username || "someone";
      var items = [];
      if (does.reply) items.push(Menu.item("Reply", "comment", function () { does.reply.click(); }));
      items.push(Menu.item("Copy link", "link", function () { Menu.copyAndSay(commentLink(c.id), "Copied the comment's link."); }));
      if (does.own) {
        if (does.edit) items.push(Menu.item("Edit…", "edit", function () { does.edit.click(); }));
        if (does.del) { items.push(Menu.sep()); items.push(Menu.item("Delete…", "trash", function () { does.del.click(); }, { danger: true })); }
      } else {
        if (does.up) items.push(Menu.item(c.user_vote === 1 ? "Take back your vote" : "Vote up", "plus", function () { does.up.click(); }));
        if (does.down) items.push(Menu.item(c.user_vote === 2 ? "Take back your vote" : "Vote down", "minus", function () { does.down(); }));
        if (reportBox) { items.push(Menu.sep()); items.push(Menu.item("Report comment…", "flag", function () { openReport(c.id, who, pg, box); })); }
      }
      Menu.open({ head: who + "'s comment", label: "Menu for " + who + "'s comment", items: items, focusBack: box }, x, y);
    };
    if (Menu) Menu.bind(thread, {
      itemOf: function (t) {
        var box = t && t.closest ? t.closest(".cmt") : null;
        return box && thread.contains(box) && box.__cmt ? box : null;
      },
      skip: "button, input, select, textarea, form, label, a",
      button: ".cmt .who .kebab",
      open: menuFor
    });

    var mark = function (before, after, placeholder) {
      if (!textarea) return;
      var v = textarea.value, s = textarea.selectionStart, e = textarea.selectionEnd;
      var inWord = function (i) { return /[\p{L}\p{N}_]/u.test(v[i] || ""); };
      if (v.slice(s, e).trim()) {
        while (/\s/.test(v[s])) s++;
        while (/\s/.test(v[e - 1])) e--;
      }
      if (before === "_" || (before !== "[" && v.slice(s, e).indexOf("\n") >= 0)) {
        if (inWord(s - 1) && inWord(s)) while (inWord(s - 1)) s--;
        if (inWord(e - 1) && inWord(e)) while (inWord(e)) e++;
      }
      var picked = v.slice(s, e) || placeholder;
      if (before === "[") picked = picked.replace(/\n+/g, " ");
      var out = before === "[" ? before + picked + after : picked.split("\n").map(function (line) {
        return line.trim() ? before + line.trim() + after : line;
      }).join("\n");
      textarea.value = v.slice(0, s) + out + v.slice(e);
      textarea.focus();
      if (picked.indexOf("\n") >= 0) textarea.setSelectionRange(s, s + out.length);
      else textarea.setSelectionRange(s + before.length, s + out.length - after.length);
      textarea.dispatchEvent(new Event("input", { bubbles: true }));
    };
    var askLink = function () {
      if (!Box) { mark("[", "](https://)", "link text"); return; }
      var s = textarea.selectionStart, e = textarea.selectionEnd, picked = textarea.value.slice(s, e);
      var wrap = el("div", "field");
      var lab = el("label", null, "Web address"); lab.htmlFor = "rt-url";
      var input = el("input"); input.type = "url"; input.id = "rt-url"; input.placeholder = "https://"; input.autocomplete = "off";
      wrap.appendChild(lab); wrap.appendChild(input);
      var b = Box.confirm({
        title: "Add a link", body: wrap, ok: "Add link", icon: "link", returnFocus: textarea,
        onOk: function (bx) {
          var url = input.value.trim();
          if (!/^https?:\/\/\S+$/i.test(url)) { bx.fieldError(input, "Give a web address that starts with http:// or https://."); return true; }
          textarea.setSelectionRange(s, e);
          mark("[", "](" + url + ")", picked || url.replace(/^https?:\/\//i, ""));
          return false;
        }
      });
      void b;
    };
    $$(".rt button[data-mark]", form || document.createElement("div")).forEach(function (btn) {
      btn.addEventListener("click", function () {
        var kind = btn.getAttribute("data-mark");
        if (kind === "bold") mark("**", "**", "bold words");
        else if (kind === "italic") mark("_", "_", "italic words");
        else askLink();
      });
    });
    var MARK_RE = /(https?:\/\/[^\s*\[\]<>]+)|\*\*([^*\n]+?)\*\*|(?<![\p{L}\p{N}_])_((?:[^_\n]|(?<=[\p{L}\p{N}])_(?=[\p{L}\p{N}]))+?)_(?![\p{L}\p{N}_])|\[([^\[\]\n]+?)\]\(([^)\s]{1,2000}?)\)/giu;
    var markUp = function (into, text) {
      var pos = 0, found = false;
      Array.from(text.matchAll(MARK_RE)).forEach(function (m) {
        if (m[1] || (m[5] && !/^https?:\/\/\S+$/i.test(m[5]))) return;
        var node = el(m[2] ? "strong" : m[3] ? "em" : "a");
        if (m[5]) { node.href = m[5]; node.rel = "noopener noreferrer nofollow"; node.target = "_blank"; }
        markUp(node, m[2] || m[3] || m[4]);
        into.appendChild(document.createTextNode(text.slice(pos, m.index)));
        into.appendChild(node);
        pos = m.index + m[0].length;
        found = true;
      });
      into.appendChild(document.createTextNode(text.slice(pos)));
      return found;
    };
    var hasMarks = function (text) { return markUp(el("p"), text); };
    var preview = function (text) {
      var out = el("p", "post-preview");
      markUp(out, text);
      return out;
    };
    var posting = false, unanswered = null;
    var postIt = function (text, after) {
      var to = { parent: parentId, page: parentPage, mark: form.__draft ? form.__draft.mark() : "" };
      var body = { text: text, parent: to.parent, page: to.page };
      if (isForum && hasMarks(text)) body.marks = true;
      var said = JSON.stringify(body), again = !!unanswered && unanswered.said === said;
      if (!again) unanswered = { said: said, id: window.MtgFetch.saveId(), at: Date.now() };
      var headers = { "X-Save-Id": unanswered.id };
      if (again) headers["X-Save-Sent-Ago"] = String(Date.now() - unanswered.at);
      return window.MtgFetch.answer(deckUrl, { method: "POST", body: said, csrf: CSRF, headers: headers }).then(function (d) {
        if (!d.lost) unanswered = null;
        if (form.__draft && !d.ok && (d.lost || d.error === "accepted")) form.__draft.unanswered(to.mark);
        after(d, to, text);
      }, function (e) {
        if (form.__draft) form.__draft.unanswered(to.mark);
        throw e;
      });
    };
    window.MtgComments = { replyTo: replyingTo, report: openReport, preview: preview, hasMarks: hasMarks };

    if (form) form.addEventListener("submit", function (e) {
      e.preventDefault();
      if (posting) return;
      var text = textarea.value.trim();
      if (!text) {
        var was = $(".notice", form); if (was) was.remove();
        var empty = el("p", "notice error", "The comment is empty: write it first.");
        empty.setAttribute("role", "alert");
        form.insertBefore(empty, form.firstChild);
        textarea.focus();
        return;
      }
      var stale = $(".notice", form);
      if (stale) stale.remove();
      var old = $(".confirmbar", form);
      if (old) old.remove();
      var thing = isForum ? "reply" : "comment";
      var landed = function (d, to, sent) {
        var old = $(".notice", form); if (old) old.remove();
        if (!d.ok) { var p = el("p", "notice error"); p.setAttribute("role", "alert"); p.appendChild(socialProblem(d, "the " + thing + " was not posted")); if (d.noConnection || d.signedOut) p.appendChild(document.createTextNode(" Your text is still in the box.")); form.insertBefore(p, form.firstChild); return; }
        var node = render(d.comment, to.parent ? to.page : 1);
        var parentBox = to.parent ? $("[data-id='" + to.parent + "']", thread) : null;
        if (parentBox) {
          var kids = $(".replies", parentBox) || parentBox.appendChild(el("div", "replies"));
          kids.appendChild(node);
        } else {
          var empty = $(".ui-empty", thread); if (empty) empty.remove();
          if (to.parent) node.setAttribute("data-loose", "");
          thread.insertBefore(node, thread.firstChild);
        }
        if (textarea.value.trim() === sent) {
          textarea.value = "";
          if (parentId === to.parent) aim(null);
        }
        if (form.__draft) form.__draft.accepted(to.mark);
        if (countEl && !to.parent) showCount((parseInt(countEl.textContent, 10) || 0) + 1);
      };
      var lost = function () {
        var old = $(".notice", form); if (old) old.remove();
        var p = el("p", "notice error", unsure("the " + thing + " was not posted") + " Your text is still in the box.");
        p.setAttribute("role", "alert");
        form.insertBefore(p, form.firstChild);
      };
      if (isForum && Box) {
        var name = form.getAttribute("data-me-name") || commentsPanel.getAttribute("data-me-name") || "";
        var wrap = el("div");
        wrap.appendChild(preview(text));
        wrap.appendChild(el("p", "muted small", "Posted publicly under “" + (name || "your Archidekt name") + "” in this thread on Archidekt. You can edit or delete it afterwards."));
        var sending = false;
        Box.confirm({
          title: "Post this reply?", body: wrap, ok: "Post reply", icon: "send", cancel: "Keep editing", returnFocus: textarea,
          onOk: function () {
            if (sending) return true;
            sending = true;
            return postIt(text, landed).then(function () { return false; }, function () { lost(); return false; });
          }
        });
        return;
      }
      var bar = el("div", "confirmbar");
      bar.appendChild(document.createTextNode("Post this comment publicly on Archidekt?"));
      var yes = el("button", "btn-primary", "Post");
      yes.type = "button";
      var no = el("button", "", "Cancel");
      no.type = "button";
      var acts = el("span", "acts");
      acts.appendChild(no); acts.appendChild(yes);
      bar.appendChild(acts);
      var send = form.querySelector("button[type=submit]"), row = send.closest(".racts") || send;
      var shut = function () { bar.remove(); send.hidden = false; };
      form.insertBefore(bar, row);
      send.hidden = true;
      if (window.MtgBox) window.MtgBox.keepOrder(acts);
      yes.focus();
      no.addEventListener("click", function () { shut(); textarea.focus(); });
      yes.addEventListener("click", function () {
        var now = textarea.value.trim();
        if (!now) { shut(); textarea.focus(); return; }
        yes.disabled = true; no.disabled = true; posting = true;
        send.hidden = false;
        postIt(now, landed).catch(lost).then(function () { posting = false; shut();
          if (document.activeElement === document.body) send.focus();
        });
      });
    });
  }
})();
