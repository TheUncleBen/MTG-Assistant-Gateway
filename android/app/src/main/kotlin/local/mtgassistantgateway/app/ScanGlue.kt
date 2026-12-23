package local.mtgassistantgateway.app

object ScanGlue {
    private val NONCE = Regex("^[a-f0-9]{16,64}$")
    private val PHOTO_URL = Regex("^(https://[A-Za-z0-9.:\\[\\]-]+|blob:[A-Za-z0-9.:/\\[\\]-]+)/[A-Za-z0-9/_.-]+$")
    const val PHOTO_DIR = "/__mtgassistant/photo"
    const val PHOTO_PATH = "$PHOTO_DIR/"
    const val PHOTO_MAX = 2400
    const val DIRECT_MS = 8000
    const val PHOTO_LOST = "photo-lost"
    private val BASE64 = Regex("^[A-Za-z0-9+/]*={0,2}$")
    val HOOKS = listOf("flattenCard", "flatTitleRegion", "infoRegionOf", "scanRegion", "showTab", "noCardFrame", "undoLastAdd")

    fun install(nonce: String): String {
        require(NONCE.matches(nonce)) { "bad nonce" }
        return INSTALL_TEMPLATE.replace("__NONCE__", nonce)
    }

    private val INSTALL_TEMPLATE: String = """
(function () {
  if (window.__mtgNative) return 'present';
  var PHOTO_MAX = $PHOTO_MAX;
  var DIRECT_MS = $DIRECT_MS;
  var PHOTO_LOST = '$PHOTO_LOST';
  var NONCE = '__NONCE__';
  var seq = 0;
  function hooks() {
    var s = window.__scan;
    if (!s || !s.state) return null;
    var ok = [${HOOKS.joinToString(", ") { "'$it'" }}].every(function (k) { return typeof s[k] === 'function'; });
    return ok ? s : null;
  }
  function send(ev) {
    ev.nonce = NONCE;
    try { if (window.MtgNative && typeof MtgNative.scanEvent === 'function') MtgNative.scanEvent(JSON.stringify(ev)); } catch (e) {}
  }
  ['auto-added', 'unsure', 'unidentified', 'undo'].forEach(function (n) {
    document.addEventListener('scan:' + n, function (e) {
      var d = e.detail || {};
      var s = hooks();
      var left = s && s.state.autoAdded ? s.state.autoAdded.length : 0; // automatic adds still there to undo
      send({ type: n, seq: seq, name: d.name || d.text || '', total: d.total, count: d.count, status: d.status, foil: !!d.foil, undoable: left });
    });
  });
  // Text recognition loading (pages from 0.7.46): the panel shows the progress, and each step tells
  // it the page is still at work on a photo it was handed.
  document.addEventListener('scan:ocr', function (e) {
    var d = e.detail || {};
    send({ type: 'ocr', seq: seq, state: String(d.state || ''), progress: typeof d.progress === 'number' ? d.progress : 0 });
  });
  var total = function (s) { return s.state.items.reduce(function (n, it) { return n + (it.quantity || 0); }, 0); };
  function statusBox() {
    var root = document.getElementById('scan-app') || document.body;
    var el = root.querySelector('#cam-status');
    if (!el) {
      el = document.createElement('div');
      el.id = 'cam-status'; el.hidden = true; el.setAttribute('data-mtg-native', '1');
      root.appendChild(el);
    }
    return el;
  }
  function dropStatusBox() {
    var el = document.querySelector('#cam-status[data-mtg-native]');
    if (el) el.remove();
  }
  function load(url) {
    return new Promise(function (resolve, reject) {
      var img = new Image();
      img.onload = function () {
        try {
          var k = Math.min(1, PHOTO_MAX / Math.max(img.naturalWidth, img.naturalHeight));
          var c = document.createElement('canvas');
          c.width = Math.max(1, Math.round(img.naturalWidth * k));
          c.height = Math.max(1, Math.round(img.naturalHeight * k));
          c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
          resolve(c);
        } catch (e) { reject(e); }
      };
      img.onerror = function () { reject(new Error('photo not loaded')); };
      img.src = url;
    });
  }
  // The photo straight from the app, for when its URL did not load (the request went past the app,
  // to the gateway, which has no such page): a photo-direct event asks the app, which answers
  // through photoData. Single use, and the bytes only ever sit in a blob: URL revoked once read.
  var direct = {};
  function loadDirect(n) {
    return new Promise(function (resolve, reject) {
      var timer = setTimeout(function () { delete direct[n]; reject(new Error(PHOTO_LOST)); }, DIRECT_MS);
      direct[n] = function (bytes) {
        clearTimeout(timer);
        delete direct[n];
        var u = URL.createObjectURL(new Blob([bytes], { type: 'image/jpeg' }));
        load(u).then(function (c) { URL.revokeObjectURL(u); resolve(c); },
          function () { URL.revokeObjectURL(u); reject(new Error(PHOTO_LOST)); });
      };
      send({ type: 'photo-direct', seq: n });
    });
  }
  async function process(s, url, n, guide) {
    var c;
    try { c = await load(url); } catch (e) { c = await loadDirect(n); }
    s.state.lastPicture = { w: c.width, h: c.height };
    // Where the dashed box was over the photo, as the page's own guide box is over its video.
    var g = guide ? { x: guide.x * c.width, y: guide.y * c.height, w: guide.w * c.width, h: guide.h * c.height }
      : { x: 0, y: 0, w: c.width, h: c.height };
    var flat = s.flattenCard(c, guide ? g : null);
    if (flat) {
      s.state.noCardFrames = 0;
      // flatInfoRegion (pages from 0.7.46) keeps the info line's second row whole; older pages lack it.
      var info = s.flatInfoRegion ? s.flatInfoRegion(flat.width, flat.height) : s.infoRegionOf(0, 0, flat.width, flat.height);
      await s.scanRegion(flat.canvas, s.flatTitleRegion(flat.width, flat.height), info, flat);
    } else if (s.state.continuous) {
      // No outline: the page counts the frame (so a card that has left comes back as new) and, after
      // a few in a row, reads the dashed box; a card found there waits on the page for a tap. A photo
      // that placed no card says so.
      if (typeof s.noOutlineFrame === 'function') {
        if (await s.noOutlineFrame(c, g) === 'read') return;
      } else {
        s.noCardFrame();
      }
      send({ type: 'no-card', seq: n, frames: s.state.noCardFrames, total: total(s) });
      return 'no-card'; // stands in for 'done'
    } else {
      // One shot of a card filling the dashed box (or the picture): title in the top band, info line bottom left.
      await s.scanRegion(c, { x: g.x + g.w * 0.06, y: g.y + g.h * 0.035, w: g.w * 0.72, h: g.h * 0.085 },
        s.infoRegionOf(g.x, g.y, g.w, g.h), null);
    }
  }
  // What the photo came to, for the panel's line: the card found (name, set, number), or the
  // name as read when no card matched, and whether the picture was blurred (pages from 0.7.46).
  function outcome(s, ev) {
    var p = s.state.pending;
    var card = p && p.card;
    ev.pending = !!p;
    ev.matched = !!card;
    ev.name = card ? String(card.name || '') : '';
    ev.set = card ? String(card.set || '').toUpperCase() : '';
    ev.number = card ? String(card.collector_number || '') : '';
    ev.read = p && p.ocr ? String(p.ocr.text || '') : '';
    ev.blurry = !!(p && p.ocr && p.ocr.blurry) || /blurred:/.test(ev.status || '');
    return ev;
  }
  window.__mtgNative = {
    ready: function () { return !!hooks(); },
    begin: function () {
      var s = hooks();
      if (!s) return 'no-scan';
      if (s.state.continuous && typeof s.stopContinuous === 'function') s.stopContinuous(); // keeps the page's Auto switch in step
      s.showTab('list'); // stops the page's own camera; the list shows what has been added so far
      s.state.pending = null; s.state.continuous = false;
      statusBox();
      // Start loading text recognition now, while the person frames the first card, rather than on
      // the first photo (the page's own camera tab, which would have started it, is not shown).
      if (s.state.ocrState === 'missing') send({ type: 'ocr', seq: seq, state: 'missing', progress: 0 });
      else if (typeof s.ensureOcr === 'function') s.ensureOcr();
      return 'ok';
    },
    setContinuous: function (on) {
      var s = hooks();
      if (!s) return 'no-scan';
      s.state.continuous = !!on;
      s.state.lastAutoKey = null; s.state.rejectedKey = null; s.state.noCardFrames = 0; s.state.lastRead = null;
      return 'ok';
    },
    onPhoto: function (url, guide) {
      var s = hooks();
      if (!s) return 'no-scan';
      var n = ++seq;
      var box = statusBox(); box.textContent = '';
      // A new photo replaces a read still waiting on the page (as the page's own Scan does), so
      // what the done event reports is this photo's outcome, never an earlier one's.
      s.state.pending = null;
      process(s, url, n, guide || null).then(function (r) {
        if (r === 'no-card') return;
        send(outcome(s, { type: 'done', seq: n, status: box.textContent, total: total(s) }));
      }, function (e) {
        send(outcome(s, { type: 'done', seq: n, status: '', error: String(e && e.message || e), total: total(s) }));
      });
      return 'ok:' + n;
    },
    photoData: function (n, b64) {
      var take = direct[n];
      if (!take) return 'stale';
      var bytes;
      try {
        var bin = atob(String(b64 || ''));
        bytes = new Uint8Array(bin.length);
        for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      } catch (e) { bytes = new Uint8Array(0); }
      take(bytes); // an empty or broken hand-over fails at once, as photo-lost
      return 'ok';
    },
    undo: function () {
      var s = hooks();
      if (!s) return 'no-scan';
      return s.undoLastAdd() ? 'ok' : 'nothing';
    },
    end: function () {
      var s = hooks();
      dropStatusBox();
      if (!s) return 'no-scan';
      s.state.continuous = false;
      if (s.state.pending) { s.showTab('camera'); return 'pending'; } // the shaky read waits there for a tap
      return 'ok';
    }
  };
  return 'installed';
})();
"""

    const val READY: String = "(function(){return !!(window.__mtgNative && window.__mtgNative.ready());})();"

    const val OWN_CAMERA: String = "(function(){return !!(window.__scan && window.__scan.ownCamera);})();"

    const val SHOW_CAMERA: String = "(function(){if (window.__scan && window.__scan.showTab) window.__scan.showTab('camera');})();"

    const val BEGIN: String = "(function(){return window.__mtgNative ? window.__mtgNative.begin() : 'no-glue';})();"

    const val END: String = "(function(){return window.__mtgNative ? window.__mtgNative.end() : 'no-glue';})();"

    const val UNDO: String = "(function(){return window.__mtgNative ? window.__mtgNative.undo() : 'no-glue';})();"

    fun setContinuous(on: Boolean): String =
        "(function(){return window.__mtgNative ? window.__mtgNative.setContinuous($on) : 'no-glue';})();"

    fun onPhoto(url: String, guide: FloatArray? = null): String {
        require(PHOTO_URL.matches(url)) { "bad photo url" }
        val g = if (guide == null) "null" else {
            require(guide.size == 4 && guide.all { it.isFinite() && it >= 0f && it <= 1f }) { "bad guide" }
            "{x:${guide[0]},y:${guide[1]},w:${guide[2]},h:${guide[3]}}"
        }
        return "(function(){return window.__mtgNative ? window.__mtgNative.onPhoto('$url', $g) : 'no-glue';})();"
    }

    fun photoData(seq: Int, base64: String): String {
        require(seq > 0) { "bad seq" }
        require(BASE64.matches(base64)) { "bad photo data" }
        return "(function(){return window.__mtgNative && window.__mtgNative.photoData ? window.__mtgNative.photoData($seq, '$base64') : 'no-glue';})();"
    }

    fun photoUrl(origin: String, n: Int): String = origin + PHOTO_PATH + n

    fun photoSeqOf(origin: String, url: String): Int? {
        if (!GatewayUrl.isGateway(origin, url) || !GatewayUrl.pathStartsWith(url, PHOTO_DIR)) return null
        val path = try {
            java.net.URI(url).path ?: return -1
        } catch (e: java.net.URISyntaxException) {
            return -1
        }
        val n = path.removePrefix(PHOTO_PATH)
        return if (path.startsWith(PHOTO_PATH) && n.length in 1..9 && n.all { it in '0'..'9' }) n.toInt() else -1
    }

    fun acceptedSeq(evaluateResult: String?): Int? {
        val m = Regex("^\"ok:(\\d+)\"$").find(evaluateResult ?: return null) ?: return null
        return m.groupValues[1].toIntOrNull()
    }
}
