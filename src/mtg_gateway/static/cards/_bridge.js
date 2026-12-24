var Bridge = (function () {
  "use strict";
  var PROTOCOL = "2026-01-26";
  var host = window.parent;
  var pending = {}, nextId = 1, hostCaps = {}, hostCtx = {}, handlers = {};

  function post(msg) { host.postMessage(msg, "*"); }
  function request(method, params) {
    return new Promise(function (resolve, reject) {
      var id = nextId++;
      pending[id] = { resolve: resolve, reject: reject };
      post({ jsonrpc: "2.0", id: id, method: method, params: params || {} });
    });
  }
  function notify(method, params) { post({ jsonrpc: "2.0", method: method, params: params || {} }); }
  function reply(id, result) { post({ jsonrpc: "2.0", id: id, result: result }); }
  function replyError(id, code, message) { post({ jsonrpc: "2.0", id: id, error: { code: code, message: message } }); }

  window.addEventListener("message", function (ev) {
    if (ev.source !== host) return;
    var m = ev.data;
    if (!m || m.jsonrpc !== "2.0") return;
    if (m.id !== undefined && m.method === undefined) {
      var p = pending[m.id];
      if (!p) return;
      delete pending[m.id];
      if (m.error) p.reject(m.error); else p.resolve(m.result);
      return;
    }
    switch (m.method) {
      case "ui/notifications/tool-result": if (handlers.result) handlers.result(m.params || {}); break;
      case "ui/notifications/host-context-changed": applyContext(m.params || {}); break;
      case "ui/notifications/tool-input": case "ui/notifications/tool-input-partial":
      case "ui/notifications/tool-cancelled": case "ui/notifications/request-teardown": break;
      case "ui/resource-teardown": if (m.id !== undefined) reply(m.id, {}); break;
      case "ping": if (m.id !== undefined) reply(m.id, {}); break;
      default: if (m.id !== undefined) replyError(m.id, -32601, "Method not found");
    }
  });

  function applyContext(ctx) {
    if (!ctx) return;
    Object.keys(ctx).forEach(function (k) { hostCtx[k] = ctx[k]; });
    var root = document.documentElement;
    if (ctx.theme) root.setAttribute("data-theme", ctx.theme);
    var vars = ctx.styles && ctx.styles.variables;
    if (vars) Object.keys(vars).forEach(function (k) {
      root.style.setProperty(k.indexOf("--") === 0 ? k : "--" + k, String(vars[k]));
    });
    var fonts = ctx.styles && ctx.styles.css && ctx.styles.css.fonts;
    if (fonts && !document.getElementById("hostfonts")) {
      var st = document.createElement("style"); st.id = "hostfonts"; st.textContent = String(fonts);
      document.head.appendChild(st);
    }
    var ins = ctx.safeAreaInsets;
    if (ins) ["top", "right", "bottom", "left"].forEach(function (side) {
      if (typeof ins[side] === "number") root.style.setProperty("--inset-" + side, ins[side] + "px");
    });
    if (ctx.displayMode) root.setAttribute("data-display", String(ctx.displayMode));
    var sw = window.screen && window.screen.width;
    if (ctx.platform === "mobile" || (sw && window.innerWidth > sw * 1.25)) root.setAttribute("data-narrow", "");
    if (handlers.context) handlers.context(hostCtx);
  }

  var sizeTimer = null, lastSize = "";
  function reportSize() {
    clearTimeout(sizeTimer);
    sizeTimer = setTimeout(function () {
      var b = document.body.getBoundingClientRect(), w = Math.ceil(b.width), h = Math.ceil(b.height);
      if (w + "x" + h === lastSize) return;
      lastSize = w + "x" + h;
      notify("ui/notifications/size-changed", { width: w, height: h });
    }, 80);
  }
  if (window.ResizeObserver) new ResizeObserver(reportSize).observe(document.body);

  function edges() {
    Array.prototype.forEach.call(document.querySelectorAll(".chips"), function (n) {
      var over = n.scrollWidth > n.clientWidth;
      n.classList.toggle("more-start", over && n.scrollLeft > 0.5);
      n.classList.toggle("more-end", over && n.scrollLeft + n.clientWidth < n.scrollWidth - 0.5);
      if (!n.dataset.edges) { n.dataset.edges = "1"; n.addEventListener("scroll", edges, { passive: true }); }
    });
  }
  if (window.ResizeObserver) new ResizeObserver(edges).observe(document.body);
  if (window.MutationObserver) new MutationObserver(edges).observe(document.body, { childList: true, subtree: true });

  var FitText = function (opts) {
    var SLACK = 0.5, NB = "\u00a0", HY = "\u2011";
    var BLOCKS = /^(block|flex|grid|table|list-item|flow-root)$/;
    var kept = new WeakMap(), known = new WeakMap(), states = new WeakMap(), blocks = [], widths = new WeakMap(), glyphs = {};
    var ctx = document.createElement("canvas").getContext("2d");
    var dirty = [document.body], due = [], queued = false, seen, clips, sizeKey = "";
    var rows = opts.rows ? opts.rows({ fits: fits, css: css, inner: inner, watch: watch }) : null;

    function fits(run, room) { return run <= room - SLACK; }
    function Look(s) { this.s = s; this.display = s.display; this.kept = {}; }
    function px(s, names) { return names.reduce(function (w, k) { return w + (parseFloat(s[k]) || 0); }, 0); }
    var LOOKS = {
      out: function (s) { return s.position === "absolute" || s.position === "fixed" || s.cssFloat !== "none"; },
      nowrap: function (s) { return s.whiteSpace === "nowrap" || s.whiteSpace === "pre"; },
      clip: function (s) { return s.overflowX !== "visible"; },
      padL: function (s) { return px(s, ["paddingLeft", "borderLeftWidth"]); },
      padR: function (s) { return px(s, ["paddingRight", "borderRightWidth"]); },
      left: function (s) { return px(s, ["marginLeft", "paddingLeft", "borderLeftWidth"]); },
      right: function (s) { return px(s, ["marginRight", "paddingRight", "borderRightWidth"]); },
      font: function (s) { return s.fontStyle + " " + s.fontWeight + " " + s.fontSize + " " + s.fontFamily; }
    };
    Object.keys(LOOKS).forEach(function (k) {
      Object.defineProperty(Look.prototype, k, { get: function () {
        return k in this.kept ? this.kept[k] : (this.kept[k] = LOOKS[k](this.s));
      } });
    });
    function css(e) {
      var c = seen.get(e);
      if (!c) seen.set(e, c = new Look(getComputedStyle(e)));
      return c;
    }
    function glyph(e, ch) {
      var s = css(e).s, font = css(e).font, key = font + ch;
      if (!(key in glyphs)) {
        if (ctx) { ctx.font = font; glyphs[key] = ctx.measureText(ch).width; }
        else glyphs[key] = parseFloat(s.fontSize) * 0.35;
      }
      return glyphs[key] + (parseFloat(s.letterSpacing) || 0) + (ch === NB ? parseFloat(s.wordSpacing) || 0 : 0);
    }
    function inner(e) { var c = css(e); return e.getBoundingClientRect().width - c.padL - c.padR; }
    function clipOf(e) {
      if (!e || e === document.body || e === document.documentElement) return document.documentElement.clientWidth;
      if (!clips.has(e)) clips.set(e, Math.min(css(e).clip ? inner(e) : Infinity, clipOf(e.parentElement)));
      return clips.get(e);
    }
    function blockOf(e) {
      while (e && e !== document.body && (/^(inline|contents)$/.test(css(e).display) || e.matches(".hyw, .brk"))) e = e.parentElement;
      return e;
    }
    function above(e) {
      do e = e.parentElement; while (e && css(e).display === "contents");
      return e;
    }
    function wider(e) {
      var out = 0, room = 0;
      for (var i = 0; i < 4 && above(e) && e !== document.body; i++) {
        var c = css(e), p = above(e), pc = css(p), flex = /flex/.test(pc.display);
        if (!(flex && !/^column/.test(pc.s.flexDirection)) && !/grid/.test(pc.display) && !/^inline-|^table-cell$/.test(c.display) && !c.out) break;
        out += c.left + c.right;
        room = Math.max(room, inner(p) - out);
        e = p;
      }
      return room;
    }
    function grows(e) {
      var pc = css(above(e));
      return /flex/.test(pc.display) && !/^column/.test(pc.s.flexDirection) && css(e).s.minWidth === "auto" && !css(e).clip;
    }

    function record(t) {
      var r = kept.get(t);
      if (r && r.drawn === t.nodeValue) return r;
      r = { src: t.nodeValue, drawn: t.nodeValue, marks: {}, no: {} };
      kept.set(t, r);
      return r;
    }
    function place(r, i) {
      for (var k in r.marks) if (+k < i) i += r.marks[k].ch.length - r.marks[k].n;
      return i;
    }
    function draw(src, marks, from, to) {
      var out = "", at = from;
      Object.keys(marks).map(Number).sort(function (a, b) { return a - b; }).forEach(function (k) {
        if (k < at || k >= to) return;
        out += src.slice(at, k) + marks[k].ch;
        at = k + marks[k].n;
      });
      return out + src.slice(at, to);
    }

    function flow(block) {
      var segs = [], cur = null, link, pre;
      function reset() { link = { sp: [], nb: [], hy: null, free: false, fixed: false, box: false, hyw: null, glue: null, el: null }; }
      function end() { cur = null; pre = 0; reset(); }
      function chunk(c) {
        if (!cur) { cur = { c: [], l: [], block: block }; segs.push(cur); }
        if (cur.c.length) {
          link.brk = !link.fixed && (link.sp.length > 0 || link.free || link.box || !!link.hy);
          cur.l.push(link);
        }
        c.pre = pre; c.post = 0;
        cur.c.push(c);
        pre = 0;
        reset();
      }
      function text(t, hyw) {
        var p = t.parentElement, r = record(t), re = /[ \t\n\r\f]+|\u00a0|[^ \t\n\r\f\u00a0]+/g, m;
        var glue = p.closest(".glue"), nowrap = css(glue && glue !== block ? glue.parentElement : p).nowrap || !!hyw;
        while ((m = re.exec(r.src))) {
          if (/^[ \t\n\r\f\u00a0]/.test(m[0])) {
            link.el = p; link.glue = glue; link.fixed = nowrap;
            if (m[0] === NB) link.nb.push({ t: t, a: m.index, n: 1 });
            else if (cur) link.sp.push({ t: t, a: m.index, n: m[0].length });
            continue;
          }
          if (!link.el) link.el = p;
          if (cur && glue && cur.c.length && !link.sp.length && !link.nb.length && css(block).s.overflowWrap !== "normal" &&
              !glue.contains(cur.c[cur.c.length - 1].el) && /\/$/.test(word(cur.c[cur.c.length - 1]))) link.free = true;
          var w = m[0], at = 0, i, ch;
          for (i = 1; i <= w.length; i++) {
            ch = w.charAt(i - 1);
            if (i < w.length && !((i > 1 && /[-\u2010\u2013\u2026\u2011\u00ad\u200b]/.test(ch)) || ch === "\u2014" ||
                (ch === "?" && /[A-Za-z]/.test(w.charAt(i))) || (ch === "}" && w.charAt(i) === "{"))) continue;
            chunk({ t: t, r: r, a: m.index + at, b: m.index + i, el: p, hyw: hyw });
            at = i;
            if (i === w.length) break;
            link.el = p; link.glue = glue; link.fixed = nowrap;
            if (ch === "-" || ch === HY) link.hy = { t: t, a: m.index + i - 1, n: 1, ch: ch };
            else link.free = true;
          }
        }
      }
      function walk(e, hyw) {
        for (var n = e.firstChild; n; n = n.nextSibling) {
          if (n.nodeType === 3) { if (n.nodeValue) text(n, hyw); continue; }
          if (n.nodeType !== 1) continue;
          var c = css(n);
          if (c.display === "none" || c.out) continue;
          if (n.tagName === "BR") { end(); continue; }
          if (n.tagName === "WBR") { link.free = true; continue; }
          if (c.display === "contents") { walk(n, hyw); continue; }
          if (BLOCKS.test(c.display)) { end(); continue; }
          if (n.matches(".hyw")) {
            link.box = c.display !== "inline"; link.hyw = n; walk(n, n);
            link.box = c.display !== "inline"; link.hyw = n; link.glue = n.closest(".glue");
            continue;
          }
          if (c.display !== "inline" || /^(IMG|svg|INPUT|SELECT|TEXTAREA|CANVAS|VIDEO)$/i.test(n.tagName)) {
            var g = n.closest(".glue"), fast = css(g ? g.parentElement : e).nowrap;
            if (fast) link.fixed = true;
            link.box = true; chunk({ atom: n, el: n }); link.box = true;
            link.fixed = fast; link.glue = g;
            continue;
          }
          pre += c.left;
          walk(n, hyw);
          var end1 = cur && cur.c[cur.c.length - 1];
          if (end1 && n.contains(end1.el)) {
            end1.post += c.right;
            if (opts.boxes && n.matches(opts.boxes)) end1.opened = n;
          }
        }
      }
      end();
      walk(block, null);
      return segs;
    }
    function rects(c) {
      if (c.rs) return c.rs;
      if (c.atom) {
        var q = c.atom.getBoundingClientRect(), s = css(c.atom).s;
        c.w = q.width + (parseFloat(s.marginLeft) || 0) + (parseFloat(s.marginRight) || 0);
        return (c.rs = [q]);
      }
      var g = document.createRange();
      g.setStart(c.t, place(c.r, c.a)); g.setEnd(c.t, place(c.r, c.b));
      c.rs = Array.prototype.filter.call(g.getClientRects(), function (x) { return x.width > 0; });
      c.w = c.rs.reduce(function (w, x) { return w + x.width; }, 0);
      return c.rs;
    }
    function below(a, b) {
      return (b.top + b.bottom) / 2 - (a.top + a.bottom) / 2 > Math.min(a.height, b.height) / 2;
    }
    function split(seg, lo, hi) {
      var last = null;
      for (var i = lo; i <= hi; i++) {
        var rs = rects(seg.c[i]);
        for (var k = 0; k < rs.length; k++) { if (last && below(last, rs[k])) return true; last = rs[k]; }
      }
      return false;
    }
    function held(l) { return l.join === undefined ? !l.brk : l.join; }
    function linkWidth(l) {
      if (!held(l)) return 0;
      var w = (l.nb.length + (l.sp.length ? 1 : 0)) * (l.nb.length || l.sp.length ? glyph(l.el, NB) : 0);
      if (l.hy) {
        var now = (l.hy.t && kept.get(l.hy.t).marks[l.hy.a] || l.hy).ch;
        if (now !== HY && !l.glue) w += glyph(l.el, HY) - glyph(l.el, "-");
      }
      return w;
    }
    function run(seg, i) {
      var lo = i, hi = i + 1, w = 0, k;
      while (lo > 0 && held(seg.l[lo - 1])) lo--;
      while (hi < seg.l.length && held(seg.l[hi])) hi++;
      for (k = lo; k <= hi; k++) { rects(seg.c[k]); w += seg.c[k].pre + seg.c[k].w + seg.c[k].post; }
      for (k = lo; k < hi; k++) w += linkWidth(seg.l[k]);
      return { lo: lo, hi: hi, w: w };
    }
    function drawn(l) {
      if (l.bound) return !l.bound.classList.contains("apart");
      if (l.glue) return l.glue.style.whiteSpace !== "normal";
      var part = l.sp[0] || l.nb[0] || l.hy, m = part && kept.get(part.t).marks[part.a];
      if (l.hy) return (m || l.hy).ch === HY;
      if (l.sp.length) return !!m && m.ch === NB;
      return l.nb.length ? !m : false;
    }
    function heldNow(l) { return l.fixed || l.brk || l.nb.length || l.bound || l.glue ? l.fixed || drawn(l) : true; }
    function settled(seg, r) {
      for (var i = r.lo; i < r.hi; i++) if (!heldNow(seg.l[i])) return false;
      return !(r.lo > 0 && heldNow(seg.l[r.lo - 1])) && !(r.hi < seg.l.length && heldNow(seg.l[r.hi]));
    }
    function state(e) {
      if (!states.has(e)) states.set(e, {});
      return states.get(e);
    }
    function idOf(l) {
      var part = l.sp[0] || l.nb[0] || l.hy;
      var no = part ? kept.get(part.t).no : l.bound ? state(l.bound) : {}, k = part ? part.a : "bound";
      return no[k] || (no[k] = { at: "", bad: {} });
    }

    function plan(b) {
      if (!b.text) {
        var s = css(b.el).s, lh = parseFloat(s.lineHeight) || parseFloat(s.fontSize) * 1.2;
        if (b.el.getBoundingClientRect().height - parseFloat(s.paddingTop) - parseFloat(s.paddingBottom) < lh * 1.6) return [];
      }
      var segs = flow(b.el), own = Math.min(inner(b.el), clipOf(b.el.parentElement)), wide = -1;
      var key = Math.round(own * 2) + "|" + css(b.el).s.fontSize, lone = b.lone;
      function roomFor(seg, r) {
        if (fits(r.w, own)) return true;
        if (wide < 0) wide = Math.min(wider(b.el), clipOf(b.el.parentElement));
        if (!wide || !fits(r.w, wide)) return false;
        return !split(seg, r.lo, r.hi) || grows(b.el);
      }
      function spills(seg, r) {
        if (wide < 0) wide = Math.min(wider(b.el), clipOf(b.el.parentElement));
        if (!wide) return false;
        var c = seg.c[r.hi], q = rects(c)[rects(c).length - 1], right = q ? q.right + c.post : 0;
        for (var a = b.el, i = 0; a && a !== document.body && i < 4; a = above(a), i++) {
          if (css(a).clip && /auto|scroll/.test(css(a).s.overflowX)) return false;
          if (right > a.getBoundingClientRect().right - css(a).padR + SLACK) return true;
        }
        return false;
      }
      function join(seg, is, room) {
        var ls = is.map(function (i) { return seg.l[i]; }), was = ls.map(function (l) { return l.join; });
        ls.forEach(function (l) { l.want = true; l.join = true; });
        var r = run(seg, is[0]), ids = ls.map(idOf);
        var ok = !ids.some(function (x) { return x.bad[key]; }) && (room ? fits(r.w, own) : roomFor(seg, r));
        if (ok && settled(seg, r) && (split(seg, r.lo, r.hi) || spills(seg, r))) {
          ok = false;
          ids.forEach(function (x) { x.bad[key] = x.bad[x.at] = 1; });
        }
        if (ok) ids.forEach(function (x, k) { if (!drawn(ls[k])) x.at = key; });
        if (!ok) ls.forEach(function (l, k) { l.join = was[k] === undefined ? false : was[k]; });
        return ok;
      }
      function free(l) { return l.brk && !l.box && !l.fixed; }

      segs.forEach(function (seg) {
        var i, k, l, L = seg.l;
        for (i = 0; i < L.length; i++) {
          l = L[i];
          if (l.nb.length && !l.brk && !l.fixed && !l.box && !l.el.closest(opts.hard)) {
            if (!join(seg, [i]) && /^\u00b7/.test(word(seg.c[i + 1])) && !fits(rects(seg.c[i]) && seg.c[i].w, own)) l.join = true;
          }
        }
        for (i = 0; i < L.length; i = k + 1) {
          for (k = i; k < L.length && L[k].hy; k++);
          if (k === i) continue;
          var is = [];
          for (var j = i; j < k; j++) if (!L[j].fixed && (L[j].glue || L[j].hy.ch === HY || named(L[j]))) is.push(j);
          if (is.length) join(seg, is);
        }
        for (i = 0; i < L.length; i++) if (L[i].glue && L[i].brk && !L[i].hy) join(seg, [i]);
        units(b, seg, join);
        for (i = 0; i < L.length; i++) {
          l = L[i];
          if (l.sp.length && free(l) && !l.glue && /^\u00b7/.test(word(seg.c[i + 1])) && l.el.closest(opts.read) && !l.el.closest(opts.hard)) {
            if (!join(seg, [i])) tail(seg, i);
          }
        }
        for (i = 0; i < L.length; i++) {
          l = L[i];
          var to = seg.c[i + 1], h = to.el.closest(opts.counts);
          if (!h || !b.el.contains(h) || h.contains(seg.c[i].el)) continue;
          if (!l.sp.length && !l.nb.length && opts.bound) { l.bound = h; join(seg, [i]); }
          else if (l.sp.length && free(l)) join(seg, [i]);
        }
      });
      lone.forEach(function (e) {
        if (!e.getClientRects().length || e.closest(opts.loneSkip)) return;
        var at = null;
        segs.forEach(function (seg) {
          for (var i = 0; i < seg.c.length; i++) if (e.contains(seg.c[i].el)) at = [seg, i];
        });
        if (!at) return;
        var seg = at[0], i = at[1], after = seg.l[i];
        if (after && !after.bound) return;
        while (i > 0 && !seg.l[i - 1].sp.length && !seg.l[i - 1].nb.length) i--;
        var l = seg.l[i - 1];
        if (!l || !l.sp.length || l.nb.length || !l.brk || l.fixed || l.join) return;
        if (l.box && !l.hyw) return;
        var a = rects(seg.c[i - 1]), c = rects(seg.c[i]);
        if (!a.length || !c.length || (!drawn(l) && !below(a[a.length - 1], c[0]))) return;
        var hs = [];
        var k;
        if (l.hyw) {
          for (k = i - 2; k >= 0 && seg.l[k].hy; k--) hs.push(k);
          for (k = i; k < seg.l.length && seg.l[k].hy; k++) hs.push(k);
        }
        if (l.hyw) {
          for (k = i; k < seg.l.length && !seg.l[k].sp.length && !seg.l[k].nb.length; k++) if (hs.indexOf(k) < 0) hs.push(k);
          var from = seg.c[i - 1], to = seg.c[k], tops = [from.hyw || from.t, l.sp[0].t, to.hyw || to.t];
          if (tops.some(function (n) { return !n || n.parentNode !== tops[0].parentNode; })) return;
          if (join(seg, [i - 1].concat(hs), true)) l.bond = [from, to];
          return;
        }
        join(seg, [i - 1], true);
      });
      segs.key = key;
      segs.space = function () { return grows(b.el) || /^inline-/.test(css(b.el).display) ? Math.min(wider(b.el), clipOf(b.el.parentElement)) : own; };
      return segs;
    }
    function word(c) { return c.t ? c.r.src.slice(c.a, c.b) : ""; }
    function named(l) {
      var h = l.el.closest(opts.holders);
      if (!h || l.el.closest("script, style, textarea, input, option")) return false;
      var name = h.getAttribute("data-card") || h.textContent.trim(), src = kept.get(l.hy.t).src;
      name = name.replace(/\u2011/g, "-");
      for (var at = src.indexOf(name); at >= 0 && name; at = src.indexOf(name, at + 1)) if (l.hy.a >= at && l.hy.a < at + name.length) return true;
      return false;
    }
    function units(b, seg, join) {
      var i, t, last = null;
      for (i = 0; i < seg.l.length; i++) {
        t = seg.c[i].t;
        if (!t || t === last || !opts.unitOk(t.parentElement, css)) continue;
        last = t;
        var src = seg.c[i].r.src, m;
        opts.units.lastIndex = 0;
        while ((m = opts.units.exec(src))) {
          for (var k = i; k < seg.l.length && seg.c[k].t === t; k++) {
            var l = seg.l[k], from = m.index, to = from + m[0].length;
            if (seg.c[k + 1].t !== t || !l.sp.length || l.fixed || l.glue || l.sp[0].a <= from || l.sp[0].a >= to) continue;
            if (join(seg, [k]) && opts.span) l.wrap = [from, to];
          }
        }
      }
    }
    function tail(seg, i) {
      var c = seg.c[i], l = seg.l[i], d = seg.c[i + 1], own = seg.block;
      if (!opts.span || !c.t || c.t !== d.t || c.b - c.a < 12 || fits(rects(c) && c.w, Math.min(inner(own), clipOf(own.parentElement)))) return;
      var a = rects(c), z = rects(d);
      if (!a.length || !z.length || !below(a[a.length - 1], z[0])) return;
      l.join = true;
      l.wrap = [c.b - 1, d.a + 1];
    }

    function changes(b, segs, out) {
      var texts = new Map(), glues = new Map(), bonds = [];
      function slot(t) {
        if (!texts.has(t)) texts.set(t, { t: t, r: kept.get(t), marks: {}, wraps: [] });
        return texts.get(t);
      }
      function mark(part, ch) { slot(part.t).marks[part.a] = { n: part.n, ch: ch }; }
      segs.forEach(function (seg) {
        seg.c.forEach(function (c) { if (c.t) slot(c.t); });
        seg.l.forEach(function (l, i) {
          var on = held(l), box = seg.c[i].atom || seg.c[i].opened;
          if (box && opts.boxes && box.matches(opts.boxes) && /^[.,;:!?)\]»”’]/.test(word(seg.c[i + 1]))) stop(box, seg.c[i + 1], segs, out);
          if (l.bound) { if (on !== drawn(l)) out.push(function () { l.bound.classList.toggle("apart", !on); }); return; }
          if (l.bond) { bonds.push(l.bond); return; }
          if (l.glue) {
            if (l.want) glues.set(l.glue, on && glues.get(l.glue) !== false);
            return;
          }
          if (l.wrap) { mark(l.sp[0], NB); slot(l.sp[0].t).wraps.push(l.wrap); return; }
          if (l.fixed && !l.want) return;
          if (on && l.join) l.sp.forEach(function (p, k) { mark(p, k || l.nb.length ? "" : NB); });
          if (!on && !l.sp.length) l.nb.forEach(function (p) { mark(p, " "); });
          if (l.hy && l.want && (on ? HY : "-") !== l.hy.ch) mark(l.hy, on ? HY : "-");
        });
      });
      glues.forEach(function (on, g) {
        var want = on ? "" : "normal";
        if (g.style.whiteSpace !== want) out.push(function () { g.style.whiteSpace = want; });
      });
      texts.forEach(function (x) {
        var now = draw(x.r.src, x.marks, 0, x.r.src.length);
        if (x.wraps.length || now !== x.r.drawn) out.push(function () { write(x, now); });
      });
      bonds.forEach(function (x) { out.push(function () { bond(x[0], x[1]); }); });
      return out;
    }
    function cut(t, at) {
      var r = kept.get(t), tail = t.splitText(at);
      function part(node, from, to) {
        var marks = {};
        Object.keys(r.marks).forEach(function (k) { if (+k >= from && +k < to) marks[k - from] = r.marks[k]; });
        kept.set(node, { src: r.src.slice(from, to), drawn: node.nodeValue, marks: marks, no: {} });
      }
      part(tail, at, r.src.length);
      part(t, 0, at);
      return tail;
    }
    function bond(from, to) {
      var first = from.hyw || from.t, last = to.hyw || to.t, home = first.parentNode;
      if (!home || last.parentNode !== home || first.closest && first.closest(".glue") || home.closest(".glue")) return;
      if ([from, to].some(function (c) { return !c.hyw && kept.get(c.t).drawn.length !== kept.get(c.t).src.length; })) return;
      if (!to.hyw && to.b < last.nodeValue.length) cut(last, to.b);
      if (!from.hyw && from.a > 0) { var tail = cut(first, from.a); if (last === first) last = tail; first = tail; }
      var g = document.createElement("span");
      g.className = "glue";
      home.insertBefore(g, first);
      while (g.lastChild !== last) g.appendChild(g.nextSibling);
    }
    function stop(box, c, segs, out) {
      var end = c.el.closest(".stop") || c.t, whole = end.previousSibling, g = document.createRange();
      if (!whole || whole.nodeType !== 1 || !whole.contains(box) || c.a !== 0) return;
      g.selectNodeContents(box);
      var w = Array.prototype.reduce.call(g.getClientRects(), function (a, q) { return a + q.width; }, 0);
      var room = segs.space(), long = !fits(w, room), hang = !long && !fits(w + c.w, room) ? -Math.ceil(c.w) + "px" : "";
      if (box.classList.contains("brk") === long) out.push(function () { box.className = long ? "brk-long" : "brk"; });
      if (end.nodeType === 1) {
        if (end.style.marginRight !== hang) out.push(function () { end.style.marginRight = hang; });
        return;
      }
      out.push(function () {
        var tie = document.createElement("span"), s = document.createElement("span"), n = c.b - c.a;
        tie.className = "glue";
        s.className = "stop";
        s.textContent = word(c);
        s.style.marginRight = hang;
        end.nodeValue = end.nodeValue.slice(n);
        whole.parentNode.insertBefore(tie, whole);
        tie.appendChild(whole);
        tie.appendChild(s);
      });
    }
    function write(x, now) {
      if (!x.wraps.length) { x.r.marks = x.marks; x.r.drawn = now; x.t.nodeValue = now; return; }
      var f = document.createDocumentFragment(), at = 0, src = x.r.src;
      function put(from, to, into) {
        if (from >= to) return;
        var t = document.createTextNode(draw(src, x.marks, from, to)), marks = {};
        Object.keys(x.marks).forEach(function (k) { if (+k >= from && +k < to) marks[k - from] = x.marks[k]; });
        kept.set(t, { src: src.slice(from, to), drawn: t.nodeValue, marks: marks, no: {} });
        into.appendChild(t);
      }
      x.wraps.sort(function (a, b) { return a[0] - b[0]; }).forEach(function (w) {
        if (w[0] < at) return;
        put(at, w[0], f);
        var s = document.createElement("span");
        s.className = "glue";
        s.textContent = src.slice(w[0], w[1]).replace(/[ \t\n\r\f]+(?=\u00b7)/, NB);
        f.appendChild(s);
        at = w[1];
      });
      put(at, src.length, f);
      x.t.parentNode.replaceChild(f, x.t);
    }

    function watch(e) {
      if (widths.has(e)) return;
      widths.set(e, e.getBoundingClientRect().width);
      if (sizes) sizes.observe(e);
    }
    function block(e, lone) {
      var el = blockOf(e);
      if (!el || el.closest("svg, script, style, textarea, select")) return;
      var b = known.get(el);
      if (!b) { b = { el: el, lone: [] }; known.set(el, b); blocks.push(b); watch(el); }
      if (!lone) b.text = true;
      else if (b.lone.indexOf(lone) < 0) b.lone.push(lone);
      redo(b);
    }
    function redo(b) { if (due.indexOf(b) < 0) due.push(b); }
    function each(root, sel, fn) {
      if (root.matches(sel)) fn(root);
      Array.prototype.forEach.call(root.querySelectorAll(sel), fn);
    }
    function blockKid(el) {
      for (var c = el.firstElementChild; c; c = c.nextElementSibling)
        if (c.namespaceURI !== "http://www.w3.org/2000/svg" && c.textContent.trim() && BLOCKS.test(css(c).display)) return true;
      return false;
    }
    function sole(e) {
      while (blockKid(e)) {
        var kids = Array.prototype.filter.call(e.childNodes, function (n) { return n.textContent.trim(); });
        if (kids.length !== 1 || kids[0].nodeType !== 1) return e;
        e = kids[0];
      }
      return e;
    }
    function find(root, out) {
      var w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), t;
      while ((t = w.nextNode())) {
        var v = t.nodeValue, p = t.parentElement;
        if (!p || v.length < 1 || p.closest(opts.hard)) continue;
        opts.units.lastIndex = 0;
        if (/[\u00b7\u00a0\u2011]/.test(v) || p.closest(".glue") || (/\S-\S/.test(v) && p.closest(opts.holders)) ||
            (/[\d(]/.test(v) && opts.units.test(v) && opts.unitOk(p, css))) block(p);
      }
      each(root, opts.counts, function (e) { if (!e.closest(opts.hard)) block(e.parentElement); });
      var over = root.parentElement && root.parentElement.closest(opts.lone);
      if (over) lonely(over);
      each(root, opts.lone, lonely);
      function lonely(e) {
        if (/^H\d$/.test(e.tagName)) e = sole(e);
        if (e.closest(opts.loneSkip) || (opts.loneNest && e.querySelector(opts.loneNest)) || (blockKid(e) && !e.matches(opts.loneAlways)) || !/\S\s+\S+\s+\S/.test(e.textContent)) return;
        block(e, e);
      }
      if (opts.boxes) each(root, opts.boxes, function (e) { block(e.parentElement); });
      if (opts.stops) opts.stops(root, out, css);
      if (rows) rows.find(root);
    }

    function changed(ms) {
      ms.forEach(function (m) { Array.prototype.forEach.call(m.addedNodes, wake); if (m.type === "characterData") wake(m.target); });
    }
    function step() {
      if (!queued) return null;
      queued = false;
      seen = new Map(); clips = new Map();
      var roots = dirty, out = [], again = [];
      dirty = [];
      roots.forEach(function (r, i) {
        if (r.isConnected && !roots.some(function (o, k) { return o !== r && (o.contains(r) && (k < i || !r.contains(o))); })) find(r, out);
      });
      var them = due;
      due = [];
      them.forEach(function (b) {
        if (!b.el.isConnected || !b.el.getClientRects().length) return;
        widths.set(b.el, b.el.getBoundingClientRect().width);
        var n = out.length;
        changes(b, plan(b), out);
        if (out.length > n) { again.push(b); if (rows) rows.sized(b.el); }
      });
      if (rows) rows.read(out);
      blocks = blocks.filter(function (b) { return b.el.isConnected; });
      return out.length ? function () {
        if (nodes) changed(nodes.takeRecords());
        out.forEach(function (f) { f(); });
        if (nodes) nodes.takeRecords();
        again.forEach(redo);
        later();
      } : null;
    }
    function now() {
      var write = step();
      if (write) write();
    }
    function later(soon) {
      if (!queued) {
        queued = true;
        if (window.MtgFrame) window.MtgFrame(step); else requestAnimationFrame(now);
      }
      if (soon) setTimeout(now, 0);
    }
    function wake(root) {
      if (root && root.nodeType === 3) root = root.parentElement;
      if (!root || root.nodeType !== 1) return;
      if (dirty.indexOf(root) < 0) dirty.push(root);
      later();
    }
    function all() {
      blocks.forEach(redo);
      if (rows) rows.all();
      later(true);
    }
    var sizes = window.ResizeObserver ? new ResizeObserver(function (es) {
      var k = window.innerWidth + "|" + getComputedStyle(document.body).fontSize;
      if (k !== sizeKey) { if (sizeKey) all(); sizeKey = k; }
      es.forEach(function (e) {
        var w = e.target.getBoundingClientRect().width, was = widths.get(e.target);
        widths.set(e.target, w);
        if (e.target === document.body || Math.abs(w - was) <= SLACK) return;
        var b = known.get(e.target);
        if (b && b.el) redo(b);
        if (rows) rows.sized(e.target);
        later(true);
      });
    }) : null;
    var nodes = window.MutationObserver ? new MutationObserver(changed) : null;
    if (sizes) sizes.observe(document.body);
    if (nodes) nodes.observe(document.body, { childList: true, subtree: true, characterData: !!opts.chars });
    document.addEventListener("toggle", function (e) { wake(e.target); }, true);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { if (document.fonts.size) all(); });
    later();
    return { wake: wake };
  };
  var HARD = "pre, code, kbd, samp, textarea, script, style, input, select, option, svg, .sr-only, [contenteditable]";
  var UNITS = "cards?|decks?|cop(?:y|ies)|entries|entry|sets?|days?|hours?|minutes?|weeks?|months?|years?|" +
    "games?|turns?|words?|lines?|members?|packages?|folders?|lists?|alerts?|changes?|rows?|tags?|kept|aside|" +
    "categories|category|printings?|reports?|times?|items?|results?|pages?|files?|symbols?|sources?|warnings?|%";
  FitText({
    read: "body", hard: HARD, span: false, bound: true, chars: true, holders: "[data-card]",
    units: new RegExp("(?<![\\p{L}\\p{N}])\\d[\\d,.]*\\s(?:" + UNITS + ")(?![\\p{L}])", "gu"),
    unitOk: function (p) { return !p.closest(HARD + ", .name, [data-name]"); },
    counts: ".head > .badge, .head > .badges > .badge",
    lone: "h1, h2, h3, p, li, .name, .sub, button, a.link",
    loneSkip: ".sr-only", loneNest: "h1, h2, h3, p, li, .name, .sub", loneAlways: "button"
  });

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }
  function $(id) { return document.getElementById(id); }

  var ICONS = {
    clock: [["circle", {cx: "12", cy: "12", r: "9"}], ["path", {d: "M12 7v5l3 2"}]],
    check: [["path", {d: "M5 12l4 4L19 6"}]],
    alert: [["circle", {cx: "12", cy: "12", r: "9"}], ["path", {d: "M12 7v6M12 16.5v.5"}]],
    pause: [["path", {d: "M9 6v12M15 6v12"}]],
    refresh: [["path", {d: "M20 12a8 8 0 1 1-2.3-5.7"}], ["path", {d: "M20 4v5h-5"}]],
    spinner: [["path", {d: "M12 3a9 9 0 1 0 9 9"}]],
    x: [["path", {d: "M6 6l12 12M18 6L6 18"}]],
    back: [["path", {d: "M9 14L4 9l5-5"}], ["path", {d: "M4 9h10a6 6 0 0 1 0 12h-3"}]],
    arrows: [["path", {d: "M4 8h13l-3-3M20 16H7l3 3"}]],
    hourglass: [["path", {d: "M7 3h10M7 21h10M8 3c0 5 8 6 8 9s-8 4-8 9M16 3c0 5-8 6-8 9"}]],
    shield: [["path", {d: "M12 3l7 3v6c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6z"}]],
    triangle: [["path", {d: "M12 4l9 16H3z"}], ["path", {d: "M12 10v4M12 17v.5"}]],
    hand: [["path", {d: "M8 13V6a1.5 1.5 0 0 1 3 0v5M11 11V4.5a1.5 1.5 0 0 1 3 0V11M14 11V6a1.5 1.5 0 0 1 3 0v7c0 4-2.5 7-6 7-2.5 0-4-1.5-5.5-3.5L4 13.5a1.5 1.5 0 0 1 2.3-1.9L8 13"}]],
    trash: [["path", {d: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"}], ["path", {d: "M10 11v6M14 11v6"}]],
    link: [["path", {d: "M10 14a4 4 0 0 1 0-5.7l3-3a4 4 0 0 1 5.7 5.7l-1.5 1.5"}], ["path", {d: "M14 10a4 4 0 0 1 0 5.7l-3 3a4 4 0 0 1-5.7-5.7l1.5-1.5"}]],
    camera: [["path", {d: "M4 8h4l2-3h4l2 3h4v11H4z"}], ["circle", {cx: "12", cy: "13", r: "3"}]],
    stats: [["path", {d: "M4 20V10M10 20V4M16 20v-7M22 20H2"}]],
    search: [["circle", {cx: "11", cy: "11", r: "7"}], ["path", {d: "M20 20l-4-4"}]]
  };
  function icon(name) {
    var ns = "http://www.w3.org/2000/svg";
    var svg = document.createElementNS(ns, "svg");
    svg.setAttribute("class", "i"); svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
    (ICONS[name] || ICONS.check).forEach(function (part) {
      var node = document.createElementNS(ns, part[0]);
      Object.keys(part[1]).forEach(function (k) { node.setAttribute(k, part[1][k]); });
      svg.appendChild(node);
    });
    return svg;
  }
  function label(node, text, cls, iconName) {
    node.replaceChildren();
    if (iconName) node.appendChild(icon(iconName));
    node.appendChild(document.createTextNode(text));
    node.className = "badge " + (cls || "");
    return node;
  }

  function scryfallImage(uid, name, version) {
    var v = version || "small";
    if (uid) return "https://api.scryfall.com/cards/" + encodeURIComponent(uid) + "?format=image&version=" + v;
    return "https://api.scryfall.com/cards/named?exact=" + encodeURIComponent(name || "") + "&format=image&version=" + v;
  }
  function picture(src, cls, big, opts) {
    var img = el("img", cls == null ? "pic" : cls), o = opts || {};
    img.alt = ""; img.loading = "lazy"; img.decoding = "async"; img.referrerPolicy = "no-referrer";
    if (big && big !== src) {
      img.srcset = src + " 146w, " + big + " 488w" + (o.large ? ", " + o.large + " 672w" : "");
      img.sizes = o.sizes || "146px";
    }
    img.src = src;
    img.onerror = function () {
      img.classList.add("none"); img.onerror = null;
      if (img.parentNode && img.getBoundingClientRect().width >= 72) {
        var ph = el("span", img.className + " ph", "Image unavailable");
        ph.setAttribute("role", "img"); ph.setAttribute("aria-label", "Image unavailable");
        img.parentNode.insertBefore(ph, img); img.style.display = "none";
      }
      if (o.onError) o.onError(img);
    };
    if (o.onLoad) img.onload = function () { o.onLoad(img); };
    return img;
  }

  function openLink(url, fallback) {
    if (!url) return;
    request("ui/open-link", { url: String(url) }).catch(function () {
      if (fallback) fallback("Open this link in your browser: " + url);
    });
  }
  function tellModel(text) {
    return request("ui/update-model-context", { content: [{ type: "text", text: String(text) }] })
      .then(function () { return true; }, function () { return false; });
  }
  function quote(v) {
    var s = String(v == null ? "" : v).replace(/[\r\n\t]+/g, " ").replace(/"/g, "'").trim();
    if (s.length > 200) s = s.slice(0, 200) + "…";
    return '"' + s + '"';
  }
  function displayModes() {
    var modes = hostCaps.availableDisplayModes || (hostCtx.availableDisplayModes) || [];
    return Array.isArray(modes) ? modes : [];
  }
  function requestDisplayMode(mode) {
    return request("ui/request-display-mode", { mode: mode }).catch(function () {});
  }
  function setStatus(text, kind) {
    var s = $("status");
    if (!s) return;
    s.textContent = text || "";
    s.className = "status" + (kind ? " " + kind : "") + (text ? "" : " hidden");
    reportSize();
  }

  function magnify() {
    Array.prototype.forEach.call(document.querySelectorAll("input[type=search]"), function (inp) {
      if (inp.parentElement && inp.parentElement.classList.contains("srch")) return;
      var w = document.createElement("span");
      w.className = "srch";
      inp.parentNode.insertBefore(w, inp);
      w.appendChild(icon("search"));
      w.appendChild(inp);
      try {
        var cs = getComputedStyle(inp), cx = document.createElement("canvas").getContext("2d");
        cx.font = cs.font;
        var em = parseFloat(cs.fontSize) || 16;
        if (inp.placeholder) w.style.setProperty("--ph", (cx.measureText(inp.placeholder).width / em).toFixed(2) + "em");
      } catch (e) {  }
    });
  }
  function shortHints() {
    var fields = Array.prototype.filter.call(document.querySelectorAll("input[data-short-ph]"), function (f) {
      f.setAttribute("data-full-ph", f.getAttribute("data-full-ph") || f.placeholder);
      return true;
    });
    if (!fields.length) return;
    var cx = document.createElement("canvas").getContext("2d");
    function fit() {
      fields.forEach(function (f) {
        var cs = getComputedStyle(f), whole = f.getAttribute("data-full-ph");
        cx.font = cs.font;
        var room = f.getBoundingClientRect().width - parseFloat(cs.borderLeftWidth) - parseFloat(cs.borderRightWidth) -
          parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
        if (!room) return;
        var want = cx.measureText(whole).width > room ? f.getAttribute("data-short-ph") : whole;
        if (f.placeholder !== want) f.placeholder = want;
      });
    }
    fit();
    if (window.ResizeObserver) { var ro = new ResizeObserver(fit); fields.forEach(function (f) { ro.observe(f); }); }
    window.addEventListener("resize", fit);
  }
  function start(appName, onResult, opts) {
    magnify();
    try { shortHints(); } catch (e) {  }
    handlers.result = onResult;
    handlers.context = opts && opts.onContext;
    request("ui/initialize", {
      appInfo: { name: appName, version: "1" },
      appCapabilities: { availableDisplayModes: (opts && opts.displayModes) || ["inline"] },
      protocolVersion: PROTOCOL
    }).then(function (res) {
      hostCaps = (res && res.hostCapabilities) || {};
      applyContext(res && res.hostContext);
      notify("ui/notifications/initialized", {});
      reportSize();
    }).catch(function () {
      setStatus((opts && opts.connectError) ||
        "This card could not connect to the chat. The same information is in the assistant's message.", "err");
    });
  }

  return {
    start: start, request: request, notify: notify, el: el, $: $, icon: icon, label: label, picture: picture, scryfallImage: scryfallImage,
    openLink: openLink, tellModel: tellModel, quote: quote, reportSize: reportSize, setStatus: setStatus,
    displayModes: displayModes, requestDisplayMode: requestDisplayMode, context: function () { return hostCtx; }
  };
})();
