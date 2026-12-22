/* Card scanner page. Plain browser JavaScript, no build step, no third-party
   network calls: the OCR engine (Tesseract.js) is self-hosted under
   /scan/static/vendor and runs on the phone; card lookups go to this gateway,
   which asks Scryfall. */
(function () {
  'use strict';

  const cfg = JSON.parse(document.getElementById('scan-config').textContent);
  const root = document.getElementById('scan-app');
  // Keyed by an opaque per-user value from the server, so one account's draft never shows for another.
  const DRAFT_KEY = 'mtg-scan-draft-v1:' + (cfg.draft || 'anon');
  const OCR_WHITELIST = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 ,'-/.";
  // The bottom-left info line of modern cards: "0472 R" over "CMR • EN" (★ instead of • on foils).
  const INFO_WHITELIST = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/•★ ";
  const LANGS = ['EN', 'DE', 'FR', 'IT', 'ES', 'PT', 'JA', 'KO', 'RU', 'ZHS', 'ZHT', 'PH'];
  const T = Object.assign({ auto_add_confidence: 80, foil_star_ink_ratio: 0.09, glare_ratio: 0.08, min_ocr_confidence: 50 },
    cfg.thresholds || {});
  const G = window.ScanGeometry || null; // card edge detection and flattening (geometry.js)
  const PHOTO_MAX = 2400; // long side of the working copy of an uploaded photo, in pixels
  // The card guide's width as a share of the viewfinder's (scan.css .guide), which shows a phone's
  // whole portrait frame: a card filling it fills 40% of the picture's width, as in the Android
  // app (TorchMath.CARD_SHARE). That holds a phone's main camera about 15 cm from the card: the
  // main lens of some phones (Samsung's Ultra models among them) cannot focus much closer, and a
  // card held closer comes out blurred. The outline search finds a card smaller or larger than the
  // guide too.
  const GUIDE_WIDTH = 0.4;
  // Below this edge steepness (see sharpnessOf) a title strip that read nothing useful is called
  // blurred, and the status line says how to get a sharp picture instead of "No match".
  // Drawn cards on the page's tests measure 70 to 115 in focus and 10 to 35 out of focus.
  const SHARP_MIN = 40;

  // Finding cards by their picture (0.7.47, picture.py): the page watches the live camera, and when a
  // card's outline holds still it sends the straightened card to the gateway, which compares its
  // artwork with every printing's. Text recognition stays for the set and number line among
  // printings that share one artwork, and for a gateway whose picture index isn't ready yet.
  const PICTURES = !!cfg.pictures;
  const SAT_KEY = 'mtg-scan-saturation'; // picture scanning: the saturation chosen, kept on this device
  const AREA_KEY = 'mtg-scan-area';   // the scan area {x, y, w} as shares of the viewfinder
  const WATCH_GAP_MS = 250;           // between looks at the live camera
  const STEADY_SHIFT = 0.03;          // a card whose corners move less than this (share of the frame) is held still
  const SAT_MIN = 0.5, SAT_MAX = 2;   // the saturation slider's range (1 = as the camera gives it)
  const UNSURE_LOOKS = 4;             // pictures of one card that may disagree before the best guess is shown
  const SEND_W = 488, SEND_H = 680;   // the straightened card sent to the gateway (a JPEG of about 50 KB)
  const AREA_DEFAULT = { x: 0.5, y: 0.5, w: GUIDE_WIDTH };

  const ASK_DELETE = new URL(location.href).searchParams.get('delete'); // an assistant's delete link
  const state = {
    items: [],            // {quantity, name, status, note, card, foil}
    setLock: '',          // lowercase set code the user says every card comes from ('' = off)
    foilDefault: false,   // treat cards as foil unless the info line says otherwise
    sessionId: null,
    sessionName: '',
    dirty: false,
    tab: ASK_DELETE ? 'sessions' : 'camera',
    stream: null,
    torch: false,         // camera torch (flash LED) on, where the track supports it
    continuous: false,    // keep scanning frames; certain matches are added without a tap
    scanning: false,      // a frame is being read right now
    autoAdded: [],        // undo stack for continuous mode: {key, name, quantity, at}
    unidentified: [],     // reads nobody could place: {text, info, strip, at}
    lastPicture: null,    // size of the last frame or photo copy that was read, in pixels
    lastAutoKey: null,    // the printing added from the last certain frame; the same card is not
                          // re-added until a different card is read with certainty or the card
                          // has left the frame (no outline for a few frames)
    rejectedKey: null,    // an auto-add the user undid: not re-added until the card has left
    noCardFrames: 0,      // consecutive continuous frames with no card outline
    lastGuideKey: null,   // the card last offered from a read of the dashed box without an outline;
                          // not offered again until the box reads something else or nothing
    lastRead: null,       // {key, res}: the previous frame's read, reused when a frame reads the same
    stats: { frames: 0, lookups: 0, reused: 0, skipped: 0 },
    ocr: null,            // Tesseract worker
    ocrState: cfg.ocr ? 'idle' : 'missing',
    pending: null,        // last resolution shown in the camera result box
    saturation: 1,        // picture scanning: colour strength, 1 = as the camera gives it (SAT_MIN..SAT_MAX)
    lastAdded: null,      // picture scanning: {res, key, quantity} of the card the added bar shows
    watching: false,      // the live camera is being watched for cards (picture scanning)
    identifying: false,   // a picture is with the gateway right now
    steady: { corners: null, n: 0 }, // the card outline in the last look, and looks in a row it held still
    holdUntilGone: false, // the card in view was handled: nothing is sent until it leaves the frame
    guesses: [],          // the cards the last unsure pictures pointed at
    miss: null,           // {blob, note}: the picture no card matched, offered to keep for the admin
    area: Object.assign({}, AREA_DEFAULT),
    installPrompt: null,
  };

  // ---------------------------------------------------------------- helpers
  // Plain words for a failed request, as a sentence with its full stop (so a note can go on after
  // it: audit P3): fetch() rejects with a TypeError when there is no connection.
  const why = (err) => {
    const said = (err instanceof TypeError || !navigator.onLine)
      ? 'no connection to the gateway. Check your connection and try again'
      : (err && err.message) || String(err);
    return /[.!?…]$/.test(said) ? said : said + '.';
  };
  const text = window.MtgText || {
    plural: (n, w) => n + ' ' + (Number(n) === 1 ? w : w + 's'),
    when: (v) => new Date(v).toLocaleString()
  };
  // The gateway's own icons (theme.py's set), their paths handed over in the page's config.
  const icon = (name) => {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('aria-hidden', 'true'); svg.setAttribute('class', 'i');
    svg.innerHTML = (cfg.icons && cfg.icons[name]) || '';
    return svg;
  };
  const cameraIcon = () => icon('camera');
  const h = (tag, attrs, ...children) => {
    const el = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v === null || v === undefined || v === false) continue;
        if (k === 'class') el.className = v;
        else if (k === 'text') el.textContent = v;
        else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v === true ? '' : v);
      }
    }
    for (const c of children) {
      if (c === null || c === undefined || c === false) continue;
      el.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return el;
  };
  const $ = (sel) => root.querySelector(sel);
  const plural = (n, word) => n + ' ' + word + (n === 1 ? '' : 's');
  const buzz = (ms) => { try { if (navigator.vibrate) navigator.vibrate(ms); } catch (e) { /* ignore */ } };

  // The gateway runs one card lookup per account at a time (HTTP 429 "busy" otherwise). The
  // page never races itself: resolve calls are queued so only one is in flight, and a busy
  // answer caused by someone else's call for this account (an assistant, another tab) is
  // retried quietly with a short back-off before the error reaches the user.
  const RESOLVE_PATH = '/scan/api/resolve';
  const BUSY_RETRY_MS = [400, 900, 1600];
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  let resolveQueue = Promise.resolve();

  function api(path, method, body) {
    if (path !== RESOLVE_PATH) return request(path, method, body, []);
    const run = resolveQueue.then(() => request(path, method, body, BUSY_RETRY_MS));
    resolveQueue = run.catch(() => {});
    return run;
  }

  async function request(path, method, body, busyRetries) {
    const opts = { method: method || 'GET', credentials: 'same-origin', headers: {} };
    if (opts.method !== 'GET') opts.headers['X-CSRF-Token'] = cfg.csrf;
    if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    const resp = await fetch(path, opts);
    let data = null;
    try { data = await resp.json(); } catch (e) { data = { ok: false, error: 'bad_response' }; }
    if (resp.status === 401) {
      clearDrafts();
      location.href = (data && data.login) || '/login?next=/scan';
      throw new Error('signed out');
    }
    if (resp.status === 429 && data && data.error === 'busy' && busyRetries.length) {
      await sleep(busyRetries[0]);
      return request(path, method, body, busyRetries.slice(1));
    }
    if (!resp.ok || !data.ok) throw new Error((data && data.message) || (data && data.error) || ('HTTP ' + resp.status));
    return data;
  }

  function clearDrafts() {
    try {
      Object.keys(localStorage).filter((k) => k.startsWith('mtg-scan-draft-')).forEach((k) => localStorage.removeItem(k));
    } catch (e) { /* ignore */ }
  }
  function saveDraft() {
    try {
      localStorage.setItem(DRAFT_KEY, JSON.stringify({
        items: state.items, sessionId: state.sessionId, sessionName: state.sessionName, dirty: state.dirty,
        setLock: state.setLock, foilDefault: state.foilDefault,
      }));
    } catch (e) { /* storage may be unavailable */ }
  }
  function loadDraft() {
    try {
      // Drafts left by other accounts on this device are dropped, never shown.
      Object.keys(localStorage).filter((k) => k.startsWith('mtg-scan-draft-') && k !== DRAFT_KEY).forEach((k) => localStorage.removeItem(k));
      const d = JSON.parse(localStorage.getItem(DRAFT_KEY) || 'null');
      if (d && Array.isArray(d.items)) {
        state.items = d.items; state.sessionId = d.sessionId || null;
        state.sessionName = d.sessionName || ''; state.dirty = !!d.dirty;
      }
      if (d && typeof d.setLock === 'string') state.setLock = d.setLock;
      if (d && typeof d.foilDefault === 'boolean') state.foilDefault = d.foilDefault;
    } catch (e) { /* ignore */ }
  }

  function loadDeviceChoices() {
    try {
      const sat = parseFloat(localStorage.getItem(SAT_KEY));
      if (isFinite(sat)) state.saturation = Math.max(SAT_MIN, Math.min(SAT_MAX, sat));
      const a = JSON.parse(localStorage.getItem(AREA_KEY) || 'null');
      if (a && [a.x, a.y, a.w].every((v) => typeof v === 'number' && isFinite(v))) state.area = clampArea(a);
    } catch (e) { /* storage may be unavailable: the defaults stand */ }
  }
  function saveDeviceChoices() {
    try { localStorage.setItem(SAT_KEY, String(state.saturation)); localStorage.setItem(AREA_KEY, JSON.stringify(state.area)); }
    catch (e) { /* storage may be unavailable */ }
  }
  /* The scan area stays inside the viewfinder (3:4) and between a quarter and nine tenths of its width. */
  function clampArea(a) {
    const w = Math.max(0.25, Math.min(0.9, a.w));
    const hw = w / 2, hh = (w * 88 / 63) * (3 / 4) / 2; // half the card's height as a share of the 3:4 box's height
    return { w, x: Math.max(hw, Math.min(1 - hw, a.x)), y: Math.max(Math.min(hh, 0.5), Math.min(1 - Math.min(hh, 0.5), a.y)) };
  }

  function addItem(res, quantity) {
    const qty = Math.max(1, quantity || res.quantity || 1);
    const card = res.card || null;
    // One line per printing and finish: a foil and a non-foil copy of the same card stay apart.
    const foil = typeof res.foil === 'boolean' ? res.foil : undefined;
    const key = card ? card.scryfall_id : null;
    const existing = key && state.items.find((it) => it.card && it.card.scryfall_id === key && isFoil(it) === isFoil(res));
    if (existing) existing.quantity = Math.min(999, existing.quantity + qty);
    else state.items.push({ quantity: qty, name: card ? card.name : (res.input && res.input.name) || res.name || '',
      status: res.status || (card ? 'exact' : 'not_found'), note: res.note || '', card, foil });
    state.dirty = true;
    saveDraft();
    renderBadge();
  }

  const totalCards = () => state.items.reduce((n, it) => n + it.quantity, 0);
  // Foil as a plain yes/no: unknown counts as non-foil, in one place, so lines and keys agree.
  const isFoil = (x) => !!(x && x.foil === true);
  const lineKey = (x) => (x && x.card ? x.card.scryfall_id + '|' + String(isFoil(x)) : null);

  // ----------------------------------------------------------------- layout
  // An explanation of the three steps: a capsule on a line of its own ("How scanning works") that
  // opens them in place, never a panel. The first visit also shows the steps in short as a notice
  // with its × (firstNote), so the camera stays on a phone's first screen; after that visit
  // ("seen") only the capsule shows; "Got it" hides it on every device (true; both kept on the
  // account, prefs.js), and the "How scanning works" capsule under the tabs brings it back open (one name for it, C5).
  const INTRO_KEY = 'scan.intro';
  const introPref = () => (window.MtgPrefs ? window.MtgPrefs.get(INTRO_KEY) : undefined);
  const introSeen = () => introPref() === true;
  // Read once: the visit that first shows the intro keeps it open however often the page redraws.
  const introFirstVisit = introPref() === undefined;
  function introCard(open) {
    const step = (n, title, text) => h('li', null, h('span', { class: 'num', text: String(n) }), h('div', null, h('strong', { text: title }), ' ', text));
    const box = h('details', { class: 'intro', id: 'intro', open: !!open },
      h('summary', { class: 'fold-btn', text: 'How scanning works' }),
      h('ol', { class: 'steps' },
        step(1, 'Scan.', PICTURES
          ? 'Hold a card inside the frame and keep it still: it is found by its picture and added at once. If it is the wrong card or printing, tap Change. No camera handy? Use the Type tab.'
          : 'Hold a card in the frame with its title in the dashed box and tap the shutter, or switch on Auto and show cards one after another. No camera handy? Use the Type tab.'),
        step(2, 'Check the list.', 'Fix a wrong match, pick the exact printing or foil, change quantities.'),
        step(3, 'Choose what to do with the cards.', 'Save them to your binder, add them to one of your decks, start a new deck, or keep the scan for later (your assistant can pick it up too).')),
      h('div', { class: 'list-actions' }, h('button', { onclick: () => { if (window.MtgPrefs) window.MtgPrefs.set(INTRO_KEY, true); box.remove(); } }, 'Got it')));
    return box;
  }
  // The first visit's notice: the three steps in a line each would push the camera off a phone's
  // first screen, so they are said in one sentence; the capsule under it has them in full.
  function firstNote() {
    const note = h('div', { class: 'notice once', id: 'scan-first', role: 'status' },
      h('span', null, h('strong', { text: 'New here? ' }), 'Scan a card, check the list, then choose what to do with the cards.'));
    note.append(h('button', { type: 'button', class: 'close icon-only', 'aria-label': 'Dismiss', title: 'Dismiss', onclick: () => note.remove() }));
    return note;
  }

  function showIntro() {
    let box = $('#intro');
    if (!box) { box = introCard(true); root.prepend(box); }
    box.open = true;
    window.scrollTo(0, 0);
    const s = box.querySelector('summary'); if (s) s.focus({ preventScroll: true });
  }

  function render() {
    root.textContent = '';
    if (!introSeen() && !state.items.length) {
      if (introFirstVisit) root.append(firstNote());
      root.append(introCard(false));
      if (introFirstVisit && window.MtgPrefs && introPref() === undefined) window.MtgPrefs.set(INTRO_KEY, 'seen');
    }
    const tabs = h('div', { class: 'hubseg tabs', role: 'tablist' },
      tabButton('camera', 'Camera'), tabButton('type', 'Type'), tabButton('list', 'List'), tabButton('sessions', 'Sessions'));
    root.append(tabs);
    root.append(h('div', { id: 'panel' }));
    root.append(h('p', { class: 'muted snote' }, 'Scanned cards stay on this gateway until you delete them. ',
      h('button', { type: 'button', class: 'tlink', id: 'how-it-works', onclick: showIntro }, 'How scanning works'), '.'));
    const installBtn = h('button', { class: 'install', id: 'install-btn', onclick: install }, 'Add to home screen');
    root.append(installBtn);
    if (state.installPrompt) installBtn.classList.add('show');
    showTab(state.tab);
  }
  function tabButton(id, label) {
    const b = h('button', { role: 'tab', 'data-tab': id, onclick: () => showTab(id, { focus: true }) }, label);
    if (id === 'list') b.append(' ', h('span', { class: 'badge' + (totalCards() ? '' : ' zero'), id: 'list-badge', text: String(totalCards()) }));
    return b;
  }
  function renderBadge() {
    const b = $('#list-badge');
    if (b) { b.textContent = String(totalCards()); b.classList.toggle('zero', !totalCards()); }  // grey at 0 (C3)
    drawTally();
  }

  /* The running count over the viewfinder while scanning: "12 cards", and the scan's value after it
     once the gateway prices scanned cards. A tap opens the list. Hidden while the list is empty. */
  function renderTally() {
    const b = h('button', { type: 'button', class: 'tally', id: 'scan-tally', hidden: true, onclick: () => showTab('list') });
    queueMicrotask(drawTally);
    return b;
  }
  function drawTally() {
    const b = $('#scan-tally'); if (!b) return;
    const n = totalCards();
    b.hidden = n === 0;
    const money = valueText();
    b.textContent = plural(n, 'card') + (money ? ' · ' + money : '');
    b.setAttribute('aria-label', plural(n, 'card') + (money ? ', worth ' + money + ',' : '') + ' in this scan. Open the list');
  }
  /* The scan's value in words for the running count and the list's summary: "$34.50", with
     "(3 without a price)" when some lines have none; '' while nothing has a price. */
  function valueText() {
    const hook = (window.__scan && window.__scan.listValue) || listValue;
    let value = null;
    try { value = hook(state.items); } catch (e) { value = null; }
    if (!value || typeof value.amount !== 'number' || !isFinite(value.amount)) return '';
    let money = '';
    try { money = new Intl.NumberFormat(undefined, { style: 'currency', currency: value.currency || 'USD' }).format(value.amount); }
    catch (e) { return ''; }
    return money + (value.unpriced ? ' (' + value.unpriced + ' without a price)' : '');
  }
  /* The scan's value: quantity times price over the lines whose printing has a price in its
     finish, as Scryfall listed it when the card was looked up (card.prices on the resolve answer:
     Scryfall's daily prices, read at most a day ago). A line with no card, or whose printing has no
     price in that finish (a foil with only a non-foil price), is counted in `unpriced` and said so;
     nothing is guessed for it. Null while no line has a price, so only the count shows. */
  function linePrice(it) {
    const prices = it && it.card && it.card.prices;
    if (!prices) return null;
    const v = parseFloat(prices[isFoil(it) ? 'usd_foil' : 'usd']);
    return isFinite(v) && v >= 0 ? v : null;
  }
  function listValue(items) {
    let amount = 0, priced = 0, unpriced = 0;
    (items || []).forEach((it) => {
      const n = Math.max(1, it.quantity || 1), v = linePrice(it);
      if (v == null) unpriced += n; else { priced += n; amount += v * n; }
    });
    return priced ? { amount: Math.round(amount * 100) / 100, currency: 'USD', priced, unpriced } : null;
  }

  /* `focus` (a tap on a tab or on "Type the card name instead"): the Type tab puts the cursor in
     the name field, so the phone keyboard opens at once. A reload landing on the tab does not. */
  function showTab(id, opts) {
    if (state.tab === 'camera' && id !== 'camera') { state.continuous = false; state.watching = false; stopCamera(); }
    state.tab = id;
    root.querySelectorAll('[role=tab]').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.tab === id)));
    const panel = $('#panel');
    panel.textContent = '';
    ({ camera: renderCamera, type: renderType, list: renderList, sessions: renderSessions })[id](panel);
    if (opts && opts.focus && id === 'type') { const inp = $('#type-input'); if (inp) { try { inp.focus(); } catch (e) { /* ignore */ } } }
  }

  // ----------------------------------------------------------------- camera
  /* Scan options: the set lock and foil default live on scan state and are set
     through the service's setSetLock / setFoilDefault below, which also save
     the draft. The field shows the code upper-case; the service stores it lower-case. */
  const scanOpts = {
    setLock: () => (getSetLock() || '').toUpperCase(),
    foil: () => !!getFoilDefault(),
    setSetLock: (code) => setSetLock(code),
    setFoil: (on) => setFoilDefault(on),
  };
  const SET_CODE = /^[A-Z0-9]{2,6}$/;

  /* The Set box (its × inside; "Set code, blank for any" is its tooltip, and the help line is read
     out, not shown) and the Foil toggle; with text reading only (a gateway whose picture index is
     not ready), the Auto toggle too. */
  const SET_HELP = 'Set code, blank for any';
  function renderScanOptions() {
    const bar = h('div', { class: 'scan-opts', role: 'group', 'aria-label': 'Scan options' });
    const input = h('input', { type: 'text', id: 'set-lock', maxlength: '6', autocapitalize: 'characters', autocomplete: 'off',
      spellcheck: 'false', placeholder: 'Any', title: SET_HELP, 'aria-describedby': 'set-lock-help', value: scanOpts.setLock() });
    const help = h('span', { id: 'set-lock-help', class: 'sr', text: SET_HELP });
    const clear = h('button', { type: 'button', class: 'clear', 'aria-label': 'Clear set', title: 'Clear set',
      onclick: () => { input.value = ''; applySet(); input.focus(); } }, icon('x'));
    const field = h('div', { class: 'setbox' }, h('label', { class: 'pre', for: 'set-lock', text: 'Set' }), input, clear);
    const applySet = () => {
      const code = input.value.toUpperCase().replace(/[^A-Z0-9]/g, '');
      input.value = code;
      const ok = code === '' || SET_CODE.test(code);
      input.setAttribute('aria-invalid', ok ? 'false' : 'true');
      bar.classList.toggle('invalid', !ok);
      bar.classList.toggle('locked', ok && code !== '');
      help.textContent = !ok ? 'Use 2 to 6 letters or digits' : code ? 'Only ' + code + ' printings' : SET_HELP;
      input.title = help.textContent;
      if (ok) scanOpts.setSetLock(code);
    };
    input.addEventListener('input', () => { input.value = input.value.toUpperCase(); });
    input.addEventListener('change', applySet);
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); applySet(); input.blur(); } });
    const sw = h('button', { type: 'button', id: 'foil-switch', class: 'switch ui-chip', role: 'switch', 'aria-checked': scanOpts.foil() ? 'true' : 'false',
      title: 'Count cards as foil unless the card says otherwise',
      onclick: () => { const on = sw.getAttribute('aria-checked') !== 'true'; sw.setAttribute('aria-checked', on ? 'true' : 'false'); scanOpts.setFoil(on); } },
      'Foil');
    bar.append(field, help, sw);
    if (!PICTURES) {
      const auto = h('button', { type: 'button', id: 'auto-switch', class: 'switch auto ui-chip', role: 'switch', 'aria-checked': state.continuous ? 'true' : 'false',
        title: phoneCamera() ? 'Scan with the phone camera, adding cards as they are read' : null,
        onclick: () => {
          if (phoneCamera()) openPhoneCamera(true);
          else if (state.continuous) stopContinuous();
          else if (!startContinuous()) setStatus('Open the camera first to scan continuously.');
        } },
        'Auto');
      document.addEventListener('scan:continuous', (e) => {
        auto.setAttribute('aria-checked', e.detail && e.detail.on ? 'true' : 'false');
        const sh = $('#shutter'); if (sh) sh.classList.toggle('live', !!(e.detail && e.detail.on));
      }, camSignal());
      bar.append(auto);
    }
    applySet();
    return bar;
  }

  /* With picture scanning the page's own live camera is the scanner everywhere (it finds cards
     while you hold them up), so the Android app shows this page as it is (MainActivity.startScan
     asks window.__scan.ownCamera). Until the gateway's picture index is ready the page reads titles,
     and inside the app (it provides window.MtgNative; a browser has none) the orange shutter, the
     viewfinder and Auto open the phone's own camera, which has the torch strength, zoom and
     exposure a page cannot reach; its camera panel hands each photo to this page (ScanGlue.kt).
     openCameraAuto (apps from 0.7.46) opens it with Auto on; an older app opens it and Auto is
     switched on there. */
  const phoneCamera = () => !PICTURES && !!(window.MtgNative && typeof window.MtgNative.openCamera === 'function');
  function openPhoneCamera(auto) {
    const n = window.MtgNative;
    if (!n) return;
    if (auto && typeof n.openCameraAuto === 'function') n.openCameraAuto(); else n.openCamera();
  }

  /* Listeners the camera tab's controls put on document are tied to one render: re-rendering the tab
     (every visit) aborts the previous set, so handlers for detached elements do not pile up. */
  let camListeners = null;
  const camSignal = () => ({ signal: camListeners ? camListeners.signal : undefined });

  function renderCamera(panel) {
    if (camListeners) camListeners.abort();
    camListeners = new AbortController();
    const app = phoneCamera();
    // In the app, while titles are read, the viewfinder is one big button that opens the phone camera.
    const video = app
      ? h('button', { type: 'button', class: 'phone-cam', id: 'open-phone-camera', onclick: () => openPhoneCamera(false) },
        h('span', { class: 'cap' }, cameraIcon(), 'Open the phone camera'))
      : h('video', { playsinline: true, autoplay: true, muted: true });
    // "Flash" (the owner, 2026-11-10): the phone's flash light, kept on while the camera is open.
    const torch = h('button', { type: 'button', class: 'torch', id: 'torch', hidden: true, 'aria-pressed': 'false',
      'aria-label': 'Flash', title: 'Flash',
      onclick: () => setTorch(!getTorch()).then(() => torch.setAttribute('aria-pressed', getTorch() ? 'true' : 'false')) },
      icon('sun'), h('span', { class: 'lbl', text: 'Flash' }));
    // The glare pill sits over the bottom of the viewfinder, where the eye already is, and shows
    // whenever the status text carries the glare warning.
    const glare = h('span', { class: 'glare-hint', id: 'glare-hint', role: 'status', hidden: true },
      icon('alert'), 'Glare: tilt the card away from the light');
    const guide = h('div', { class: 'guide', id: 'scan-guide' }, PICTURES ? null : h('div', { class: 'title' }),
      h('span', { class: 'grip', 'aria-hidden': 'true' }));
    const areaBtn = h('button', { type: 'button', class: 'area-btn', id: 'area-btn', 'aria-pressed': 'false', 'aria-label': 'Scan area', hidden: app,
      title: 'Move or resize the scan area', onclick: () => editArea(true) }, icon('scan'), h('span', { class: 'lbl', text: 'Scan area' }));
    const zoom = h('div', { class: 'zoom-chips', id: 'zoom-chips', role: 'group', 'aria-label': 'Zoom', hidden: true });
    const settingsBtn = PICTURES ? h('button', { type: 'button', class: 'cam-settings-btn', id: 'settings-btn', 'aria-label': 'Camera settings',
      title: 'Camera settings', 'aria-haspopup': 'dialog', onclick: () => openSettings() }, icon('settings')) : null;
    const cam = h('div', { class: 'camera' + (PICTURES ? ' pictures' : '') + (app ? ' app' : ''), id: 'camera' }, video, guide,
      h('div', { class: 'flash', id: 'flash' }), renderTally(), torch, settingsBtn, areaBtn, zoom, glare, renderAreaBar());
    placeGuide(guide);
    bindPinch(cam);
    if (PICTURES) {
      renderPictureCamera(panel, cam, video);
      return;
    }
    // Under the viewfinder, not over it: at large text sizes it would cover the scan area.
    const hint = h('p', { class: 'cam-hint', id: 'cam-hint', text: app ? 'Tap the shutter to scan with the phone camera, with its torch and zoom.'
      : 'Hold the camera about 15 cm (6 in) from the card, the card in the frame and its name in the dashed box.' });
    const status = h('p', { class: 'muted', id: 'cam-status', role: 'status', text: '' });
    // No capture attribute: Photo means "choose a picture" everywhere (Chrome on Android would
    // open the camera with one, the app's file chooser never does); the camera is the camera.
    const file = h('input', { type: 'file', accept: 'image/*', id: 'photo-file', class: 'sr',
      onchange: (e) => e.target.files[0] && scanFile(e.target.files[0]) });
    // (With picture scanning there is no shutter at all: renderPictureCamera.)
    const shutterLabel = app ? 'Scan with the phone camera' : 'Scan card';
    const shutter = h('button', { class: 'shutter', id: 'shutter', title: shutterLabel, 'aria-label': shutterLabel,
      onclick: () => (app ? openPhoneCamera(false) : captureFrame(video)) }, cameraIcon(), h('span', { class: 'sr', text: shutterLabel }));
    // Photo, the capture button in the middle, Type: one row.
    const controls = h('div', { class: 'controls' },
      h('label', { class: 'btn ctl', for: 'photo-file', title: 'Scan a photo from your pictures' }, icon('image'), h('span', { text: 'Photo' })), shutter,
      h('button', { class: 'ctl', title: 'Type the card name instead', onclick: () => showTab('type', { focus: true }) }, icon('edit'), h('span', { text: 'Type' })));
    const options = renderScanOptions();
    // Status and the match result sit between the preview and the control bar,
    // so on a phone the thing to confirm is right above the thumb.
    panel.append(h('div', { class: 'cam-panel' }, options, cam, hint, status, h('div', { id: 'result' }), controls, file));
    if (state.ocrState === 'missing') {
      status.textContent = 'On-device text recognition is not installed on this gateway; use Photo or Type, or ask the owner to run the asset fetch step.';
    }
    const camCtl = h('div', { class: 'cam-ctl', id: 'cam-ctl', hidden: true });
    cam.after(camCtl);
    cam.append(renderToast());
    status.after(renderUnidentified());
    // Text recognition starts loading with the camera (in the app, at once: the phone camera's
    // first photo needs it, and the glue starts it again when that camera opens).
    if (app) { if (cfg.ocr) ensureOcr(); }
    else startCamera(video).then(() => { if (cfg.ocr) ensureOcr(); });
    if (state.pending) showResult(state.pending);
    else if (state.miss) showMiss(state.miss);
  }

  /* Picture scanning (the owner, 2026-11-10): the camera takes the screen and works on its own. Over its
     corners only the count, Flash, Camera settings, Scan area and zoom; under it one thin bar with
     the last card added (Change, Undo), or what to do. The rest (brightness, saturation, Set, Foil,
     Photo, Type) is in Camera settings, so nothing sits over the card. */
  function renderPictureCamera(panel, cam, video) {
    const file = h('input', { type: 'file', accept: 'image/*', id: 'photo-file', class: 'sr',
      onchange: (e) => { closeSettings(); if (e.target.files[0]) scanFile(e.target.files[0]); } });
    const bar = h('div', { class: 'added-bar', id: 'added-bar' },
      h('div', { class: 'txt' }, h('div', { class: 'what' }), h('span', { class: 'check', hidden: true, text: 'Check it' }),
        h('p', { class: 'muted', id: 'cam-status', role: 'status', text: '' })),
      h('button', { type: 'button', id: 'change-card', class: 'secondary', hidden: true, onclick: () => changeAdded() }, 'Change'),
      h('button', { type: 'button', id: 'undo-card', class: 'secondary', hidden: true, onclick: undoAdded }, 'Undo'));
    panel.append(h('div', { class: 'cam-panel pictures' }, cam, bar, h('div', { id: 'result' }), file, renderSettings()));
    drawAdded();
    applySaturation();
    fitCamera(true);
    window.addEventListener('resize', () => fitCamera(false), camSignal());
    startCamera(video).then(() => { if (state.stream) startWatching(video); });
    if (state.miss) showMiss(state.miss);
  }
  /* The camera fills the screen under the site's bar and the tabs, above the added bar (and the
     phone's tab bar), never less than a usable 260 px. On opening, the page scrolls so the tabs sit
     at the top and the whole camera is in view: the heading and the intro stay one scroll up. */
  function fitCamera(scroll) {
    const cam = $('#camera'); if (!cam || !cam.classList.contains('pictures')) return;
    const bar = $('#added-bar');
    const top = document.querySelector('.topbar');
    const topH = top ? top.getBoundingClientRect().height : 0;
    const tabs = root.querySelector('.tabs');
    const tabbar = document.querySelector('.tabbar');
    const tb = tabbar ? tabbar.getBoundingClientRect() : null;
    const below = tb && tb.height && tb.top > window.innerHeight / 2 ? window.innerHeight - tb.top : 0;
    const free = window.innerHeight - topH - (tabs ? tabs.offsetHeight + 8 : 0) - (bar ? bar.offsetHeight : 0) - below - 24;
    // where the camera's top must be to show: under the site's bar, and under the tabs where they
    // are sticky. A text size that grew after the page opened makes the page taller above it and
    // the tabs taller over it, which left the camera's top out of view: the page scrolls again then
    const sticky = !!tabs && getComputedStyle(tabs).position === 'sticky';
    const lead = topH + (sticky ? tabs.offsetHeight + 16 : 0);
    if (!scroll && cam.getBoundingClientRect().top < lead - 1) scroll = true;
    // never past the bottom of the screen from where it sits now
    const room = window.innerHeight - cam.getBoundingClientRect().top - (bar ? bar.offsetHeight + 8 : 0) - below - 12;
    // nor left under it: what stands over the camera grew (the first visit's notice at a large
    // text size) and its least height no longer fits where it sits, so the page scrolls to it
    if (!scroll && room < 260) scroll = true;
    cam.style.height = Math.max(260, Math.round(scroll ? free : Math.min(free, room))) + 'px';
    if (scroll && tabs) {
      const r = cam.getBoundingClientRect();
      const end = r.bottom + (bar ? bar.offsetHeight + 8 : 0);
      // the tabs stay in view above it on a phone, where they are sticky
      const target = sticky
        ? r.top + window.scrollY - topH - tabs.offsetHeight - 16
        : tabs.getBoundingClientRect().top + window.scrollY - topH - 8;
      if (end > window.innerHeight - below || r.top < lead - 1) window.scrollTo(0, Math.max(0, target));
      // where the page could scroll to decides: the camera ends just above the added bar
      const now = cam.getBoundingClientRect().top;
      const fit = window.innerHeight - now - (bar ? bar.offsetHeight + 8 : 0) - below - 12;
      cam.style.height = Math.max(260, Math.round(Math.min(fit, free + 200))) + 'px';
    }
  }
  /* Colour strength: applied by the page to the preview and to every picture sent, the same on
     every phone (a camera's own saturation control is rare and differs per phone). */
  function applySaturation() {
    const v = $('#camera video'); if (v) v.style.filter = state.saturation === 1 ? '' : 'saturate(' + state.saturation + ')';
  }
  function renderSettings() {
    const pct = (v) => Math.round(v * 100) + '%';
    const out = h('output', { text: pct(state.saturation) });
    const sat = h('input', { type: 'range', min: String(SAT_MIN), max: String(SAT_MAX), step: '0.05', value: String(state.saturation),
      'aria-label': 'Saturation', id: 'saturation',
      oninput: (e) => { state.saturation = parseFloat(e.target.value) || 1; out.textContent = pct(state.saturation); applySaturation(); },
      onchange: () => saveDeviceChoices() });
    const reset = h('button', { type: 'button', class: 'reset', 'aria-label': 'Reset saturation', title: 'Reset saturation',
      onclick: () => { state.saturation = 1; sat.value = '1'; out.textContent = pct(1); applySaturation(); saveDeviceChoices(); } }, icon('undo'));
    const box = h('div', { class: 'scan-box cam-settings', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Camera settings' },
      h('h2', { text: 'Camera settings' }),
      h('div', { class: 'cam-ctl', id: 'cam-ctl', hidden: true }),
      h('div', { class: 'cam-ctl' }, h('label', { class: 'ctl' }, h('span', { class: 'ico', 'aria-hidden': 'true' }, icon('image')),
        h('span', { class: 'lbl', text: 'Saturation' }), sat, out, reset)),
      renderScanOptions(),
      h('div', { class: 'set-acts' },
        h('label', { class: 'btn secondary', for: 'photo-file', title: 'Scan a photo from your pictures' }, icon('image'), h('span', { text: 'Scan a photo' })),
        h('button', { type: 'button', class: 'secondary', onclick: () => { closeSettings(); showTab('type', { focus: true }); } }, icon('edit'), h('span', { text: 'Type a name' }))),
      h('div', { class: 'acts' }, h('button', { type: 'button', class: 'primary', id: 'settings-done', onclick: () => closeSettings() }, 'Done')));
    const scrim = h('div', { class: 'scan-box-scrim cam-settings-scrim', id: 'cam-settings', hidden: true,
      onclick: (e) => { if (e.target === scrim) closeSettings(); } }, box);
    scrim.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.preventDefault(); closeSettings(); } });
    return scrim;
  }
  function openSettings() {
    const sc = $('#cam-settings'); if (!sc) return;
    syncCameraUi();
    sc.hidden = false; state.changing = true;
    const first = sc.querySelector('input,button'); if (first) first.focus();
  }
  function closeSettings() {
    const sc = $('#cam-settings'); if (!sc || sc.hidden) return;
    sc.hidden = true; state.changing = false;
    const b = $('#settings-btn'); if (b) b.focus();
  }

  /* Continuous mode: a toast over the viewfinder for each automatic add, with Undo. */
  function renderToast() {
    const text = h('span', { class: 'txt' });
    const undo = h('button', { type: 'button', class: 'undo', onclick: () => { if (!undoLastAdd()) hide(); } }, 'Undo');
    const toast = h('div', { class: 'toast', id: 'auto-toast', role: 'status', hidden: true }, text, undo);
    let timer = null;
    const hide = () => { toast.hidden = true; };
    const show = (msg, canUndo, ms) => {
      text.textContent = msg; undo.hidden = !canUndo; toast.hidden = false;
      clearTimeout(timer); timer = setTimeout(hide, ms);
    };
    document.addEventListener('scan:auto-added', (e) => {
      const d = e.detail || {}; const c = d.card || {};
      const where = c.set ? ' (' + c.set.toUpperCase() + ' ' + c.collector_number + ')' : '';
      show('Added ' + (d.name || '?') + where + (d.foil ? ', foil' : '') + ' · ' + (d.total != null ? plural(d.total, 'card') : ''), true, 6000);
    }, camSignal());
    document.addEventListener('scan:undo', (e) => {
      const d = e.detail || {};
      show('Removed ' + (d.name || '?') + ' · ' + (d.total != null ? plural(d.total, 'card') : ''), state.autoAdded.length > 0, 4000);
    }, camSignal());
    document.addEventListener('scan:continuous', (e) => { if (!(e.detail && e.detail.on)) hide(); }, camSignal());
    return toast;
  }

  /* Reads nobody could place: a counter under the status that opens a tray of the strips read,
     each with the suggestions to tap or a Type button that carries the text to the Type tab. */
  function renderUnidentified() {
    const count = h('span', { class: 'count', text: '0' });
    const list = h('ul', { class: 'plain unid-list', id: 'unid-list' });
    const tray = h('div', { class: 'unid-tray', hidden: true }, h('p', { class: 'muted', text: 'Cards the scanner could not place. Tap a suggestion, or type the name.' }), list);
    const toggle = h('button', { type: 'button', class: 'secondary unid-toggle', id: 'unid-toggle', 'aria-expanded': 'false', hidden: true,
      onclick: () => { tray.hidden = !tray.hidden; toggle.setAttribute('aria-expanded', tray.hidden ? 'false' : 'true'); } },
      count, ' unidentified');
    const draw = () => {
      const n = state.unidentified.length;
      count.textContent = String(n);
      toggle.hidden = n === 0;
      if (n === 0) { tray.hidden = true; toggle.setAttribute('aria-expanded', 'false'); }
      list.textContent = '';
      state.unidentified.slice().reverse().forEach((u) => {
        const chips = h('div', { class: 'chips' });
        (u.suggestions || []).slice(0, 4).forEach((name) => chips.append(h('button', { type: 'button', class: 'secondary',
          onclick: () => { dropUnidentified(u); pickName(name); } }, name)));
        const typeBtn = h('button', { type: 'button', class: 'typebtn', onclick: () => {
          dropUnidentified(u); showTab('type');
          const inp = $('#type-input'); if (inp) { inp.value = u.text || ''; inp.dispatchEvent(new Event('input')); inp.focus(); }
        } }, 'Type the name');
        const dismiss = h('button', { type: 'button', class: 'dismiss', 'aria-label': 'Dismiss', title: 'Dismiss', onclick: () => dropUnidentified(u) }, icon('x'));
        list.append(h('li', null,
          u.strip ? h('img', { class: 'strip', src: u.strip, alt: 'Title strip as read' }) : '',
          h('div', { class: 'read' }, h('span', { class: 'ocr', text: u.text ? 'read: ' + u.text : 'nothing readable' }), chips,
            h('div', { class: 'actions' }, typeBtn, dismiss))));
      });
    };
    const dropUnidentified = (u) => { const i = state.unidentified.indexOf(u); if (i >= 0) state.unidentified.splice(i, 1); draw(); };
    document.addEventListener('scan:unidentified', draw, camSignal());
    draw();
    return h('div', { class: 'unid', id: 'unid' }, toggle, tray);
  }

  /* The brightness slider, only when the camera reports the range; zoom is the chips over the
     viewfinder and two fingers on it (renderZoomChips, bindPinch). */
  function renderCameraControls(box) {
    const ranges = cameraRanges();
    box.textContent = '';
    const chips = $('#zoom-chips'); if (chips) renderZoomChips(chips, ranges.zoom);
    const specs = [
      { key: 'exposureCompensation', label: 'Brightness', ico: 'sun', fmt: (v) => (v > 0 ? '+' : '') + v.toFixed(1),
        reset: (r) => Math.min(r.max, Math.max(r.min, 0)) },
    ];
    specs.forEach((sp) => {
      const r = ranges[sp.key]; if (!r) return;
      const out = h('output', { text: sp.fmt(r.value) });
      const input = h('input', { type: 'range', min: String(r.min), max: String(r.max), step: String(r.step || (r.max - r.min) / 20),
        value: String(r.value), 'aria-label': sp.label,
        oninput: (e) => { out.textContent = sp.fmt(parseFloat(e.target.value)); },
        onchange: (e) => { setCamera({ [sp.key]: parseFloat(e.target.value) }); } });
      const reset = h('button', { type: 'button', class: 'reset', 'aria-label': 'Reset ' + sp.label.toLowerCase(), title: 'Reset ' + sp.label.toLowerCase(),
        onclick: () => { const v = sp.reset(r); input.value = String(v); out.textContent = sp.fmt(v); setCamera({ [sp.key]: v }); } }, icon('undo'));
      box.append(h('label', { class: 'ctl' }, h('span', { class: 'ico', 'aria-hidden': 'true' }, icon(sp.ico)),
        h('span', { class: 'lbl', text: sp.label }), input, out, reset));
    });
    box.hidden = !box.children.length;
  }

  async function startCamera(video) {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setStatus('This browser cannot open the camera here; use the Photo button.');
      $('#shutter').hidden = true;
      return;
    }
    try {
      state.stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1440 } }, audio: false,
      });
      video.srcObject = state.stream;
      await video.play().catch(() => {});
      syncCameraUi();
    } catch (err) {
      setStatus('Camera unavailable: ' + cameraProblem(err) + '. Use the Photo button or type the name.');
      const sh = $('#shutter'); if (sh) sh.hidden = true;
      syncCameraUi();
    }
  }
  function stopCamera() {
    if (state.stream) { state.stream.getTracks().forEach((t) => t.stop()); state.stream = null; }
    state.torch = false;
  }

  /* Torch (flash LED) through the camera track. Chrome on Android exposes it as a track
     capability; iOS Safari does not, so torchSupported() is false there and controls stay hidden. */
  function videoTrack() { return state.stream ? state.stream.getVideoTracks()[0] || null : null; }
  function torchSupported() {
    const t = videoTrack();
    try { return !!(t && t.getCapabilities && t.getCapabilities().torch); } catch (e) { return false; }
  }
  async function setTorch(on) {
    const t = videoTrack();
    if (!t || !torchSupported()) return false;
    try { await t.applyConstraints({ advanced: [{ torch: !!on }] }); state.torch = !!on; return true; } catch (e) { return false; }
  }
  const getTorch = () => state.torch;
  /* Other camera controls the track may report: zoom and exposure compensation (brightness).
     Chrome on Android exposes both when the camera does; Safari exposes zoom from 17.0. Each
     is a {min, max, step} range or null, and setCamera applies one or more at once. */
  function cameraRanges() {
    const t = videoTrack(); const out = { zoom: null, exposureCompensation: null };
    if (!t || !t.getCapabilities) return out;
    let caps = {}; let cur = {};
    try { caps = t.getCapabilities() || {}; cur = t.getSettings ? t.getSettings() || {} : {}; } catch (e) { return out; }
    ['zoom', 'exposureCompensation'].forEach((k) => {
      const c = caps[k];
      if (c && typeof c.min === 'number' && typeof c.max === 'number' && c.max > c.min) {
        out[k] = { min: c.min, max: c.max, step: c.step || 0, value: typeof cur[k] === 'number' ? cur[k] : c.min };
      }
    });
    return out;
  }
  async function setCamera(values) {
    const t = videoTrack(); if (!t) return false;
    const ranges = cameraRanges(); const clamped = {};
    Object.keys(values || {}).forEach((k) => {
      const r = ranges[k]; let v = values[k];
      if (r && typeof v === 'number') v = Math.min(r.max, Math.max(r.min, v));
      clamped[k] = v;
    });
    try { await t.applyConstraints({ advanced: [clamped] }); return true; } catch (e) { return false; }
  }
  /* The torch button and the sliders follow the track: called whenever the camera (re)starts. */
  function syncCameraUi() {
    const tb = $('#torch');
    if (tb) { tb.hidden = !torchSupported(); tb.setAttribute('aria-pressed', getTorch() ? 'true' : 'false'); }
    const box = $('#cam-ctl'); if (box) renderCameraControls(box);
  }
  // A themed yes/no bar next to the button that asked (never the browser's confirm box).
  function askConfirm(anchor, text, onYes) {
    const old = anchor.parentNode && anchor.parentNode.querySelector(':scope > .confirmbar');
    if (old) old.remove();
    const yes = h('button', { class: 'danger', type: 'button' }, 'Yes');
    const no = h('button', { class: 'secondary', type: 'button' }, 'Cancel');
    const bar = h('div', { class: 'confirmbar', role: 'alertdialog', 'aria-label': text }, h('span', { text: text }), yes, no);
    const done = () => { bar.remove(); anchor.focus(); };
    no.addEventListener('click', done);
    yes.addEventListener('click', () => { bar.remove(); onYes(); });
    bar.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.preventDefault(); done(); } });
    anchor.insertAdjacentElement('afterend', bar);
    yes.focus();
  }
  // Plain words for the camera API's error names.
  const CAMERA_ERRORS = {
    NotFoundError: 'no camera was found on this device',
    DevicesNotFoundError: 'no camera was found on this device',
    NotAllowedError: 'the browser was not allowed to use the camera',
    PermissionDeniedError: 'the browser was not allowed to use the camera',
    NotReadableError: 'another app is using the camera',
    TrackStartError: 'another app is using the camera',
    OverconstrainedError: 'no camera matches the requested settings',
    SecurityError: 'the camera is blocked on this page',
    AbortError: 'the camera stopped unexpectedly'
  };
  function cameraProblem(err) {
    return (err && CAMERA_ERRORS[err.name]) || 'the camera could not be started';
  }
  /* A scan is reading a picture (scanRegion marks the viewfinder busy), or Auto is on. */
  function scanning() {
    const cam = $('#camera');
    return !!state.continuous || !!(cam && cam.classList.contains('busy'));
  }
  function setStatus(text) {
    const s = $('#cam-status'); if (s) s.textContent = text;
    const glare = /glare on the card/i.test(text || '');
    const g = $('#glare-hint'); if (g) g.hidden = !glare;
    const cam = $('#camera'); if (cam) cam.classList.toggle('glare', glare);
  }

  let ocrLoading = null;
  async function ensureOcr() {
    if (state.ocr || state.ocrState === 'missing' || state.ocrState === 'failed') return state.ocr;
    if (window.__scanOcrOverride) { state.ocrState = 'ready'; return null; }
    // A scan started while the engine is still loading waits for it instead of failing.
    if (state.ocrState === 'loading' && ocrLoading) { await ocrLoading; return state.ocr; }
    ocrLoading = loadOcr();
    await ocrLoading;
    return state.ocr;
  }
  /* The first load fetches about 8 MB (the service worker keeps it for later visits). Its progress
     is one number over the whole load: the engine script, then the steps the engine reports, each
     an equal share. It shows in the status line and goes out as a scan:ocr event ({state,
     progress}), which the Android app's camera panel shows while it has the camera; there each
     event also tells the app the page is still working on the photo it was given. */
  const OCR_STEPS = ['script', 'loading tesseract core', 'initializing tesseract', 'loading language traineddata', 'initializing api'];
  function ocrProgress(step, progress) {
    const i = OCR_STEPS.indexOf(step);
    if (i < 0 || state.ocrState !== 'loading') return; // recognising a card reports through here too
    const p = Math.max(state.ocrProgress || 0, (i + Math.max(0, Math.min(1, progress || 0))) / OCR_STEPS.length);
    state.ocrProgress = p;
    setStatus('Getting text recognition ready (first use downloads about 8 MB): ' + Math.round(p * 100) + '%');
    emit('ocr', { state: 'loading', progress: p });
  }
  async function loadOcr() {
    state.ocrState = 'loading'; state.ocrProgress = 0;
    ocrProgress('script', 0);
    try {
      await loadScript(cfg.static + '/vendor/tesseract.min.js');
      ocrProgress('script', 1);
      const worker = await window.Tesseract.createWorker('eng', 1, {
        workerPath: cfg.static + '/vendor/worker.min.js',
        corePath: cfg.static + '/vendor/core',
        langPath: cfg.static + '/vendor/lang',
        gzip: false,
        workerBlobURL: false,
        logger: (m) => { if (m && m.status) ocrProgress(m.status, typeof m.progress === 'number' ? m.progress : 0); },
      });
      await worker.setParameters({ tessedit_pageseg_mode: '7', tessedit_char_whitelist: OCR_WHITELIST, preserve_interword_spaces: '1' });
      state.ocr = worker; state.ocrState = 'ready'; state.ocrProgress = 1;
      // In the app the hint under the viewfinder already says to tap the shutter. A scan that
      // waited for the engine (scanRegion, or Auto) goes on with its own words: Ready would
      // write over them.
      if (!scanning() && !PICTURES) setStatus(phoneCamera() ? '' : 'Ready. Hold the card flat and tap Scan.');
      emit('ocr', { state: 'ready', progress: 1 });
    } catch (err) {
      state.ocrState = 'failed';
      setStatus('Text recognition could not be loaded, so names cannot be read from pictures. You can still type them on the Type tab.');
      emit('ocr', { state: 'failed' });
    }
  }
  function loadScript(src) {
    return new Promise((resolve, reject) => {
      if (window.Tesseract) return resolve();
      const s = document.createElement('script');
      s.src = src; s.onload = resolve; s.onerror = () => reject(new Error('could not load ' + src));
      document.head.append(s);
    });
  }

  /* Map the scan area (the guide, a 63:88 box the person can move and resize, see placeGuide) and
     the dashed title box inside it back to pixels of the video frame, which is shown with
     object-fit: cover. */
  function guideGeometry(video, el) {
    const vw = video.videoWidth, vh = video.videoHeight;
    const ew = el.clientWidth, eh = el.clientHeight;
    const scale = Math.max(ew / vw, eh / vh);
    const offX = (ew - vw * scale) / 2, offY = (eh - vh * scale) / 2;
    // The scan area as drawn (it can be moved and resized); a centred box of GUIDE_WIDTH without one.
    const guide = el.querySelector && el.querySelector('.guide');
    if (guide && guide.offsetWidth) {
      const r = guide.getBoundingClientRect(), c = el.getBoundingClientRect();
      return { scale, offX, offY, gw: r.width, gh: r.height, gx: r.left - c.left, gy: r.top - c.top };
    }
    const gw = ew * GUIDE_WIDTH, gh = gw * 88 / 63;
    return { scale, offX, offY, gw, gh, gx: (ew - gw) / 2, gy: (eh - gh) / 2 };
  }
  /* The dashed name box and the info block inside a card-shaped box (the guide, in pixels of the
     picture): the name box skips the mana cost on the right. */
  function guideTitleRegion(g) { return { x: g.x + g.w * 0.04, y: g.y + g.h * 0.04, w: g.w * 0.92 * 0.80, h: g.h * 0.085 }; }
  function titleRegion(video, el) { return guideTitleRegion(guideRegion(video, el)); }

  function preprocess(source, region, targetH) {
    targetH = targetH || 96;
    const scale = targetH / region.h;
    const c = document.createElement('canvas');
    c.width = Math.round(region.w * scale); c.height = targetH;
    const ctx = c.getContext('2d', { willReadFrequently: true });
    ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(source, region.x, region.y, region.w, region.h, 0, 0, c.width, c.height);
    const img = ctx.getImageData(0, 0, c.width, c.height);
    const d = img.data; const n = d.length / 4;
    const gray = new Float32Array(n); let lo = 255, hi = 0;
    for (let i = 0; i < n; i++) {
      const g = 0.299 * d[i * 4] + 0.587 * d[i * 4 + 1] + 0.114 * d[i * 4 + 2];
      gray[i] = g; if (g < lo) lo = g; if (g > hi) hi = g;
    }
    // Stretch contrast between the 2nd and 98th percentile.
    const hist = new Uint32Array(256); for (let i = 0; i < n; i++) hist[gray[i] | 0]++;
    let acc = 0, p2 = 0, p98 = 255;
    for (let v = 0; v < 256; v++) { acc += hist[v]; if (acc >= n * 0.02) { p2 = v; break; } }
    acc = 0; for (let v = 255; v >= 0; v--) { acc += hist[v]; if (acc >= n * 0.02) { p98 = v; break; } }
    const span = Math.max(1, p98 - p2);
    // Card titles are dark text on a light bar for most frames; invert when the bar is dark.
    let sum = 0; for (let i = 0; i < n; i++) sum += gray[i];
    const invert = sum / n < 110;
    for (let i = 0; i < n; i++) {
      let v = Math.max(0, Math.min(255, ((gray[i] - p2) / span) * 255));
      if (invert) v = 255 - v;
      d[i * 4] = d[i * 4 + 1] = d[i * 4 + 2] = v; d[i * 4 + 3] = 255;
    }
    ctx.putImageData(img, 0, 0);
    return c;
  }

  function cleanOcr(text) {
    let t = (text || '').replace(/[^A-Za-z0-9 ,'\-\/.]/g, ' ').replace(/\s+/g, ' ').trim();
    t = t.replace(/^[^A-Za-z]+/, '').replace(/[\s,\-\/.']+$/, '');
    // The title bar's left edge reads as a letter in front of the name: a lone lower-case one
    // ("l Sol Ring") or one glued to the capital the name starts with ("fSolRing"). Printed names
    // start with a capital, so neither can be part of the name.
    t = t.replace(/^[a-z]\s+(?=[A-Z0-9])/, '').replace(/^[a-z](?=[A-Z])/, '');
    // Mana symbols that slipped through read as lone digits or single letters at the end.
    t = t.replace(/(\s+[0-9A-Za-z]){1,3}$/, (m) => (/^(\s+[A-Z])+$/.test(m) || /\d/.test(m) ? '' : m));
    return t.trim();
  }

  /* kind: 'title' (one line of mixed case) or 'info' (two short upper-case lines). The info read
     also returns word boxes so the glyph between set code and language can be measured. */
  async function recognize(canvas, kind) {
    if (window.__scanOcrOverride) return window.__scanOcrOverride(canvas, kind || 'title');
    const worker = await ensureOcr();
    if (!worker) throw new Error('text recognition is not available');
    const info = kind === 'info';
    await worker.setParameters({
      tessedit_pageseg_mode: info ? '6' : '7',
      tessedit_char_whitelist: info ? INFO_WHITELIST : OCR_WHITELIST,
      preserve_interword_spaces: '1',
    });
    const { data } = await worker.recognize(canvas, {}, info ? { text: true, blocks: true } : { text: true });
    const words = [];
    (data.blocks || []).forEach((b) => (b.paragraphs || []).forEach((p) => (p.lines || []).forEach((l) =>
      (l.words || []).forEach((w) => words.push({ text: w.text, bbox: w.bbox, confidence: w.confidence })))));
    return { text: data.text, confidence: data.confidence, words };
  }

  /* Bottom-left info block of a modern-frame card, as a fraction of the card guide. */
  function infoRegionOf(gx, gy, gw, gh) {
    return { x: gx + gw * 0.03, y: gy + gh * 0.925, w: gw * 0.44, h: gh * 0.06 };
  }
  function infoRegion(video, el) { const g = guideRegion(video, el); return infoRegionOf(g.x, g.y, g.w, g.h); }

  /* "0472 R\nCMR • EN" -> {number: '472', rarity: 'R', set: 'cmr', lang: 'en', foil: true|false|null}.
     Collector numbers lose their leading zeros, which is how Scryfall keys them. */
  function parseInfoLine(text, words, canvas) {
    const out = { number: '', rarity: '', set: '', lang: '', foil: null, raw: (text || '').trim() };
    const lines = (text || '').split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
    for (const line of lines) {
      const num = line.match(/^(\d{1,4})(?:\s*\/\s*\d{1,4})?(?:\s+([CURMSLT]))?\b/);
      if (num && !out.number) { out.number = num[1].replace(/^0+(?=\d)/, ''); out.rarity = num[2] || ''; continue; }
      const langRe = new RegExp('\\b(' + LANGS.join('|') + ')\\b');
      const lm = line.match(langRe);
      if (lm) {
        const before = line.slice(0, lm.index);
        const setm = before.match(/\b([A-Z0-9]{2,6})\b/);
        if (setm && /[A-Z]/.test(setm[1])) out.set = setm[1].toLowerCase();
        out.lang = lm[1].toLowerCase();
        if (/★/.test(before)) out.foil = true;
        else if (/•/.test(before)) out.foil = false;
        else if (words && canvas && out.set) out.foil = foilFromGlyph(words, out.set, lm[1], canvas);
      }
    }
    return out;
  }

  /* Tesseract rarely reads • or ★ as such. Measure the ink of whatever sits between the set code
     and the language on the preprocessed (black on white) strip: a star is far heavier than a dot. */
  function foilFromGlyph(words, setCode, lang, canvas) {
    const setW = words.find((w) => (w.text || '').toUpperCase().replace(/[^A-Z0-9]/g, '') === setCode.toUpperCase());
    const langW = words.find((w) => (w.text || '').toUpperCase().replace(/[^A-Z]/g, '') === lang.toUpperCase());
    if (!setW || !langW || !setW.bbox || !langW.bbox) return null;
    const x0 = Math.max(0, Math.floor(setW.bbox.x1) + 1), x1 = Math.min(canvas.width, Math.ceil(langW.bbox.x0) - 1);
    const y0 = Math.max(0, Math.floor(Math.min(setW.bbox.y0, langW.bbox.y0)));
    const y1 = Math.min(canvas.height, Math.ceil(Math.max(setW.bbox.y1, langW.bbox.y1)));
    if (x1 - x0 < 3 || y1 - y0 < 3) return null;
    const d = canvas.getContext('2d', { willReadFrequently: true }).getImageData(x0, y0, x1 - x0, y1 - y0).data;
    let dark = 0; const n = d.length / 4;
    for (let i = 0; i < n; i++) if (d[i * 4] < 128) dark++;
    const ratio = dark / n;
    return ratio >= T.foil_star_ink_ratio;
  }

  const setSetLock = (code) => { state.setLock = String(code || '').trim().toLowerCase().replace(/[^a-z0-9]/g, '').slice(0, 6); saveDraft(); };
  const getSetLock = () => state.setLock;
  const setFoilDefault = (on) => { state.foilDefault = !!on; saveDraft(); };
  const getFoilDefault = () => state.foilDefault;

  /* The card guide box in video pixels (where the card should be). */
  function guideRegion(video, el) {
    const g = guideGeometry(video, el);
    return { x: (g.gx - g.offX) / g.scale, y: (g.gy - g.offY) / g.scale, w: g.gw / g.scale, h: g.gh / g.scale };
  }
  /* Title and info crops on a flattened (edge-detected, perspective-corrected) card. With the
     geometry known, the title crop runs wider than the guide's dashed box: long names reach the
     mana cost, and cleanOcr drops the symbols that slip in. It starts 7% in, past the black border
     and the title bar's own edge (about 4.5% to 7% of the card's width), which text recognition
     reads as an l or an f in front of the name; the name itself starts near 9.5%. */
  function flatTitleRegion(w, h) { return { x: w * 0.07, y: h * 0.035, w: w * 0.835, h: h * 0.085 }; }

  /* Find the card's edges and flatten it; null when no convincing outline is found, in which
     case the caller reads the guide-box regions of the raw frame as before. With a guide box the
     card is looked for around the box first, then anywhere in the picture: a card held further
     back than the box (a phone whose lens cannot focus that close) is smaller than the box. */
  function flattenCard(source, rect) {
    if (!G || window.__scanNoFlatten) return null;
    try { return G.flattenCard(source, rect) || (rect ? G.flattenCard(source, null) : null); } catch (e) { return null; }
  }
  /* On a flattened card the info crop reaches 1% further down, to 0.5% above the card's bottom
     edge: the second line ("FRC • EN") ends close to that edge, and an outline found a pixel or two
     large on the 480 px working copy (about 0.5% of a card) would otherwise cut through it. Below
     the line there is only the card's own border, never the table. */
  function flatInfoRegion(w, h) { const r = infoRegionOf(0, 0, w, h); r.h += h * 0.01; return r; }
  function flatRegions(flat) {
    return { title: flatTitleRegion(flat.width, flat.height), info: flatInfoRegion(flat.width, flat.height) };
  }

  async function captureFrame(video) {
    const cam = $('#camera');
    if (!video.videoWidth) { setStatus('Camera is not ready yet.'); return; }
    const flash = $('#flash'); flash.classList.add('on'); setTimeout(() => flash.classList.remove('on'), 60);
    const frame = document.createElement('canvas');
    frame.width = video.videoWidth; frame.height = video.videoHeight;
    frame.getContext('2d').drawImage(video, 0, 0);
    state.lastPicture = { w: frame.width, h: frame.height };
    const flat = flattenCard(frame, guideRegion(video, cam));
    if (flat) {
      state.noCardFrames = 0; // an outline was found, whatever the title read says
      const plain = state.continuous ? null : { source: frame, region: titleRegion(video, cam), info: infoRegion(video, cam) };
      const r = flatRegions(flat); await scanRegion(flat.canvas, r.title, r.info, flat, plain); return;
    }
    if (state.continuous) { await noOutlineFrame(frame, guideRegion(video, cam)); return; }
    await scanRegion(frame, titleRegion(video, cam), infoRegion(video, cam), null);
  }

  /* A photo as a working copy with its long side at most PHOTO_MAX px, which holds every detail
     the OCR can use. Phone photos run to 200 MP (16,320 x 12,240), about 800 MB decoded whole. An
     <img> reads only the file's header (and its EXIF orientation) when it loads, and drawing it
     smaller decodes it straight to a reduced size: in Chromium a 200 MP JPEG drawn this way raised
     the browser's memory by about 75 MB. createImageBitmap with resize options looks like the tool
     for this but decodes the whole picture first (over 1 GB more for the same photo, and four
     times slower), so it is not used. Null when the picture cannot be opened. */
  async function photoCanvas(file, url) {
    const img = await new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = rej; i.src = url; })
      .catch(() => null);
    if (!img) return null;
    const k = Math.min(1, PHOTO_MAX / Math.max(img.naturalWidth, img.naturalHeight));
    const c = document.createElement('canvas');
    c.width = Math.max(1, Math.round(img.naturalWidth * k)); c.height = Math.max(1, Math.round(img.naturalHeight * k));
    c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
    return c;
  }

  async function scanFile(file) {
    const url = URL.createObjectURL(file);
    try {
      const c = await photoCanvas(file, url);
      if (!c) { setStatus(unreadablePhoto(file)); return; }
      state.lastPicture = { w: c.width, h: c.height };
      if (PICTURES) {
        // Found by its picture: the card straightened from its edges, or failing that the middle of
        // the photo in a card's shape.
        const flatP = flattenCard(c, null);
        let region = null;
        if (!flatP) {
          const w = Math.min(c.width, c.height * 63 / 88), hh = w * 88 / 63;
          region = { x: (c.width - w) / 2, y: (c.height - hh) / 2, w, h: hh };
        }
        clearResult();
        await identifyPicture(sendable(flatP ? flatP.canvas : c, region), flatP, { force: true, guide: !flatP });
        return;
      }
      // A photo of one card: find its edges anywhere in the picture and flatten it. Failing
      // that, assume the card fills the picture: title in the top band, info line bottom left.
      const flat = flattenCard(c, null);
      const plain = { source: c, region: { x: c.width * 0.06, y: c.height * 0.035, w: c.width * 0.72, h: c.height * 0.085 },
        info: infoRegionOf(0, 0, c.width, c.height) };
      if (flat) { const r = flatRegions(flat); await scanRegion(flat.canvas, r.title, r.info, flat, plain); return; }
      await scanRegion(plain.source, plain.region, plain.info, null);
    } catch (e) {
      setStatus('Could not read that photo: ' + ((e && e.message) || e) + '.');
    } finally { URL.revokeObjectURL(url); }
  }

  /* Why a picture would not open. Browsers on Android and most desktops cannot show HEIC/HEIF,
     the "high efficiency" format some phone cameras save in. */
  function unreadablePhoto(file) {
    const heic = /hei[cf]/i.test((file && file.type) || '') || /\.hei[cf]$/i.test((file && file.name) || '');
    return heic
      ? 'This photo is in HEIC format, which this browser cannot open. Choose a JPEG or PNG picture, or use the camera.'
      : 'Could not open that picture. Choose a JPEG or PNG photo, or use the camera.';
  }

  /* Read the info line (set code, collector number, language, foil star) if the crop is given.
     Any failure here just means "unknown"; the title read decides whether a scan succeeded. */
  async function readInfoLine(source, region) {
    if (!region) return null;
    try {
      const strip = preprocess(source, region, 96);
      const ocr = await recognize(strip, 'info');
      const info = parseInfoLine(ocr.text, ocr.words, strip);
      info.confidence = ocr.confidence;
      return info;
    } catch (e) { return null; }
  }

  /* What the resolver is asked for: the title as read, plus set and number when the info line
     read cleanly (or the set lock supplies the set), and foil from the star or the default.
     Without a number the set alone still goes along, so a set lock narrows a name lookup. */
  function cardRequest(text, info) {
    const req = { name: text };
    const set = (info && info.set) || state.setLock;
    if (set && info && info.number) { req.set = set; req.collector_number = info.number; }
    else if (set) req.set = set;
    if (info && info.lang) req.lang = info.lang;
    if (info && typeof info.foil === 'boolean') req.foil = info.foil;
    else if (state.foilDefault) req.foil = true;
    return req;
  }

  /* Share of blown-out pixels in the title crop, before contrast stretching hides it. */
  function glareOf(source, region) {
    if (!G) return 0;
    try {
      const c = document.createElement('canvas');
      c.width = Math.max(1, Math.round(region.w / 4)); c.height = Math.max(1, Math.round(region.h / 4));
      c.getContext('2d').drawImage(source, region.x, region.y, region.w, region.h, 0, 0, c.width, c.height);
      return G.glareRatio(c);
    } catch (e) { return 0; }
  }

  /* The flattened card turned upside down. */
  function turned(source) {
    const c = document.createElement('canvas'); c.width = source.width; c.height = source.height;
    const ctx = c.getContext('2d'); ctx.translate(c.width, c.height); ctx.rotate(Math.PI); ctx.drawImage(source, 0, 0);
    return c;
  }
  /* The title read. A card that lay sideways (flattened upright one way or the other, see
     geometry.js) is read both ways up. An upright outline is read once, and only when that reads no
     name, or a shaky one, upside down too (a card laid down the other way round). Either way the
     way up that reads a name with more confidence is kept, so a card the right way up that reads
     cleanly costs one read, as before. When no way up reads a name at all, the strip is read once
     more without its top and bottom tenth: the title bar's own outline along its edges can make
     text recognition read nothing in a strip that is otherwise clean. The source returned is the
     card the right way up, for the info line and the art. */
  async function readTitle(source, region, flat) {
    const once = async (src, r) => {
      const strip = preprocess(src, r || region);
      const ocr = await recognize(strip, 'title');
      const text = cleanOcr(ocr.text);
      // A run of more than 20 letters is no word of a card name (the longest are about 17, such as
      // Indestructibility): it is the texture of the art or the text box read as letters.
      const name = text.length >= 3 && !/[A-Za-z]{21}/.test(text);
      const weak = !name || (ocr.confidence != null && ocr.confidence < T.min_ocr_confidence);
      return { source: src, strip, ocr, weak, score: (name ? 1000 : 0) + (ocr.confidence || 0) };
    };
    const first = await once(source);
    if (!flat || !(flat.sideways || first.weak)) return first;
    const other = await once(turned(source));
    const best = other.score > first.score ? other : first;
    if (best.score >= 1000) return best;
    const inner = await once(best.source, { x: region.x, y: region.y + region.h * 0.1, w: region.w, h: region.h * 0.8 });
    return inner.score > best.score ? inner : best;
  }

  /* How steep the edges in a title strip are (preprocess's black on white, 0-255): the 99th
     percentile of the step between neighbouring pixels. Printed letters in focus step from paper to
     ink within a pixel or two; out of focus the same step is spread over many pixels. */
  function sharpnessOf(strip) {
    try {
      const w = strip.width, h = strip.height;
      const d = strip.getContext('2d', { willReadFrequently: true }).getImageData(0, 0, w, h).data;
      const hist = new Uint32Array(256); let n = 0;
      for (let y = 0; y < h; y++) {
        for (let x = 1; x < w; x++) {
          const i = (y * w + x) * 4;
          hist[Math.abs(d[i] - d[i - 4])]++; n++;
          if (y > 0) { hist[Math.abs(d[i] - d[i - w * 4])]++; n++; }
        }
      }
      let acc = 0;
      for (let v = 255; v >= 0; v--) { acc += hist[v]; if (acc >= n * 0.01) return v; }
      return 0;
    } catch (e) { return 255; }
  }
  const BLUR_HINT = ' The picture is blurred: hold the camera still, a little further from the card, and let it focus before the shot.';

  /* source: the flattened card or the raw frame; region/info: title and info crops in its pixels;
     flat: the flattening result (corners, score, sideways) or null when the guide box was used as is.
     plain: { source, region, info } as read without an outline, for a sideways outline that reads
     no name either way up: it may have been a box inside an upright card (its art), not a card.
     opts.guide: Auto reading the dashed box because no outline was found (noOutlineFrame). */
  async function scanRegion(source, region, info, flat, plain, opts) {
    const guide = !!(opts && opts.guide);
    const cam = $('#camera'); const shutter = $('#shutter');
    cam && cam.classList.add('busy'); if (shutter) shutter.disabled = true;
    setStatus('Reading the card name…');
    try {
      const read = await readTitle(source, region, flat);
      source = read.source;
      const { strip, ocr } = read;
      const sharpness = sharpnessOf(strip);
      // Blur is named only when the read went wrong: a sharp enough read is never held up by it.
      const blurHint = flat && read.weak && sharpness < SHARP_MIN ? BLUR_HINT : '';
      const glare = glareOf(source, region);
      const glareHint = glare >= T.glare_ratio ? ' Glare on the card: tilt it away from the light.' : '';
      const text = cleanOcr(ocr.text);
      if (text.length < 3 && flat && flat.sideways && plain) return await scanRegion(plain.source, plain.region, plain.info, null);
      if (guide && (text.length < 3 || (ocr.confidence != null && ocr.confidence < T.min_ocr_confidence))) {
        guideNothing(); return; // an empty box, or the table read as letters: nothing to look up
      }
      if (text.length < 3) {
        // Say which step failed: no card outline at all is a background or framing problem, an
        // outline with no readable name is focus, light or glare.
        setStatus(flat
          ? 'Found the card but could not read its name.' + (glareHint || blurHint || ' Hold it steady in good light, a little further away if the picture is blurred.')
          : 'Could not find the card’s edges or read a name.' + (glareHint || ' Lay the card on a plain background that contrasts with its border (a light one for a black-bordered card), name at the top, and keep it inside the frame.'));
        return;
      }
      if (state.continuous) {
        state.stats.frames++;
        if (ocr.confidence != null && ocr.confidence < T.min_ocr_confidence) {
          // Too shaky to be worth a lookup: keep the read for later without asking the server.
          state.stats.skipped++;
          keepUnidentified({ status: 'not_found', card: null, suggestions: [],
            ocr: { text, confidence: ocr.confidence, strip: strip.toDataURL('image/png'), info: null } }, glareHint || blurHint);
          return;
        }
      }
      setStatus('Reading the set and number…');
      const infoRead = await readInfoLine(source, info);
      const req = cardRequest(text, infoRead);
      // Reuse is keyed on the title and info line as read; the art hash differs frame to frame.
      const readKey = JSON.stringify(req);
      if (flat && window.ScanArt) { const ah = window.ScanArt.hashCard(source); if (ah) req.art_hash = ah; }
      let res;
      if (state.continuous && state.lastRead && state.lastRead.key === readKey) {
        // The same title and info line as the previous frame: the answer has not changed.
        state.stats.reused++;
        res = Object.assign({}, state.lastRead.res);
      } else {
        setStatus('Looking up “' + text + '”' + (req.set && req.collector_number ? ' (' + req.set.toUpperCase() + ' ' + req.collector_number + ')' : '') + '…');
        const out = await api('/scan/api/resolve', 'POST', { cards: [req] });
        state.stats.lookups++;
        res = out.cards[0];
        if (state.continuous) state.lastRead = { key: readKey, res: Object.assign({}, res) };
      }
      res.ocr = { text, confidence: ocr.confidence, strip: strip.toDataURL('image/png'), info: infoRead,
        glare, flattened: !!flat, edges: flat ? flat.score : null, sampled: flat ? flat.sampled : null,
        picture: state.lastPicture, guide, sharpness, blurry: !!flat && !res.card && sharpness < SHARP_MIN };
      if (state.continuous) { await handleContinuous(res, glareHint); return; }
      state.pending = res; showResult(res);
      setStatus((res.card ? 'Matched. Tap Add, or pick another card.' : 'No match. Pick from the suggestions or type the name.')
        + (glareHint || (res.ocr.blurry ? BLUR_HINT : '')));
      buzz(res.status === 'exact' ? 30 : [20, 40, 20]);
    } catch (err) {
      setStatus('Scan failed: ' + why(err));
    } finally {
      cam && cam.classList.remove('busy'); if (shutter) shutter.disabled = false;
    }
  }

  // ------------------------------------------------------- printing picker
  /* Every printing of a card, for the picker (art thumbnails come from card.image_art). */
  async function loadPrints(oracleId) {
    const out = await api('/scan/api/prints?oracle_id=' + encodeURIComponent(oracleId || ''), 'GET');
    return out.cards || [];
  }
  /* Finishes a printing comes in; a one-finish printing decides foil on its own. No finish list
     (items saved before finishes were recorded) means unknown, so both choices stay open. */
  function foilChoices(card) {
    const f = (card && card.finishes) || [];
    if (!f.length) return { foil: true, nonfoil: true };
    return { foil: f.includes('foil') || f.includes('etched'), nonfoil: f.includes('nonfoil') };
  }
  /* Swap the printing on a result or a list item for another printing of the same card. Returns
     false (and changes nothing) for a different card. */
  function choosePrinting(target, print) {
    if (!target || !target.card || !print || !print.scryfall_id) return false;
    // Same card only: by oracle id when the target has one (the print must then carry it too),
    // else by name for items saved before oracle ids were recorded.
    if (target.card.oracle_id) { if (target.card.oracle_id !== print.oracle_id) return false; }
    else if (print.name !== target.card.name) return false;
    target.card = print;
    target.status = 'printing';
    target.note = 'printing chosen by hand';
    const can = foilChoices(print);
    if (!can.nonfoil) target.foil = true; else if (!can.foil) target.foil = false;
    const merged = lineChanged(target);
    emit('printing', { name: print.name, set: print.set, collector_number: print.collector_number, foil: target.foil, merged });
    return true;
  }
  /* After a list line's printing or finish changed: save, and fold it into another line that now
     names the same printing and finish (quantities summed, the moved line removed). Returns true
     when lines were merged. A pending result is not a line and nothing happens. */
  function lineChanged(target) {
    const i = state.items.indexOf(target);
    if (i < 0) return false;
    const twin = state.items.find((it) => it !== target && it.card && target.card
      && it.card.scryfall_id === target.card.scryfall_id && isFoil(it) === isFoil(target));
    if (twin) { twin.quantity = Math.min(999, twin.quantity + target.quantity); state.items.splice(i, 1); }
    state.dirty = true; saveDraft(); renderBadge();
    return !!twin;
  }
  /* Foil on or off for a result or a list item; refused when the printing has no such finish. */
  function setFoil(target, on) {
    if (!target) return false;
    const can = foilChoices(target.card);
    if (on && !can.foil) return false;
    if (!on && !can.nonfoil) return false;
    target.foil = !!on;
    lineChanged(target);
    return true;
  }

  // ------------------------------------------------------- picture scanning
  /* The scan area: where the guide sits in the viewfinder ({x, y} its centre, w its width, all as
     shares of the viewfinder), moved and resized by the person (phones put their cameras in
     different places) and kept on this device. Cards are still found anywhere in view: the area
     says where to hold them, and where the edge search looks first. */
  function placeGuide(guide) {
    const a = state.area;
    guide.style.left = (a.x * 100) + '%';
    guide.style.top = (a.y * 100) + '%';
    guide.style.width = (a.w * 100) + '%';
  }
  function renderAreaBar() {
    const done = h('button', { type: 'button', class: 'done', onclick: () => editArea(false) }, icon('check'), h('span', { text: 'Done' }));
    const reset = h('button', { type: 'button', class: 'secondary', onclick: () => {
      state.area = Object.assign({}, AREA_DEFAULT); saveDeviceChoices();
      const g = $('#scan-guide'); if (g) placeGuide(g);
    } }, 'Reset');
    return h('div', { class: 'area-bar', id: 'area-bar', hidden: true },
      h('span', { class: 'txt', text: 'Drag the frame to move it; drag its corner to resize. Arrow keys and + − work too.' }), reset, done);
  }
  function editArea(on) {
    const cam = $('#camera'), guide = $('#scan-guide'), bar = $('#area-bar'), btn = $('#area-btn');
    if (!cam || !guide) return;
    cam.classList.toggle('editing', !!on);
    if (bar) bar.hidden = !on;
    if (btn) { btn.setAttribute('aria-pressed', on ? 'true' : 'false'); btn.hidden = !!on; }
    if (on) {
      guide.setAttribute('tabindex', '0'); guide.setAttribute('role', 'application');
      guide.setAttribute('aria-label', 'Scan area. Arrow keys move it, plus and minus resize it.');
      bindArea(cam, guide);
      guide.focus();
    } else {
      guide.removeAttribute('tabindex'); guide.removeAttribute('role'); guide.removeAttribute('aria-label');
      if (guide._areaOff) { guide._areaOff(); guide._areaOff = null; }
      saveDeviceChoices();
      if (btn) btn.focus();
    }
  }
  function bindArea(cam, guide) {
    if (guide._areaOff) return;
    let drag = null;
    const down = (e) => {
      if (!cam.classList.contains('editing')) return;
      const r = cam.getBoundingClientRect();
      drag = { id: e.pointerId, resize: !!(e.target.closest && e.target.closest('.grip')), x0: e.clientX, y0: e.clientY,
        a: Object.assign({}, state.area), W: r.width, H: r.height };
      try { guide.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
      e.preventDefault();
    };
    const move = (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const dx = (e.clientX - drag.x0) / drag.W, dy = (e.clientY - drag.y0) / drag.H;
      state.area = clampArea(drag.resize ? Object.assign({}, drag.a, { w: drag.a.w + dx * 2 }) : { x: drag.a.x + dx, y: drag.a.y + dy, w: drag.a.w });
      placeGuide(guide);
    };
    const up = (e) => { if (drag && e.pointerId === drag.id) { drag = null; saveDeviceChoices(); } };
    const key = (e) => {
      const step = e.shiftKey ? 0.1 : 0.02; const a = Object.assign({}, state.area);
      if (e.key === 'ArrowLeft') a.x -= step; else if (e.key === 'ArrowRight') a.x += step;
      else if (e.key === 'ArrowUp') a.y -= step; else if (e.key === 'ArrowDown') a.y += step;
      else if (e.key === '+' || e.key === '=') a.w += step; else if (e.key === '-' || e.key === '_') a.w -= step;
      else if (e.key === 'Enter' || e.key === 'Escape') { e.preventDefault(); editArea(false); return; }
      else return;
      e.preventDefault(); state.area = clampArea(a); placeGuide(guide); saveDeviceChoices();
    };
    guide.addEventListener('pointerdown', down); guide.addEventListener('pointermove', move);
    guide.addEventListener('pointerup', up); guide.addEventListener('pointercancel', up);
    guide.addEventListener('keydown', key);
    guide._areaOff = () => {
      guide.removeEventListener('pointerdown', down); guide.removeEventListener('pointermove', move);
      guide.removeEventListener('pointerup', up); guide.removeEventListener('pointercancel', up);
      guide.removeEventListener('keydown', key);
    };
  }

  /* Zoom: a chip for each step the camera reports (0.6×, 1×, 2×, 3×...), and two fingers on the
     viewfinder for anything between. Only where the camera reports a zoom range. */
  function renderZoomChips(box, r) {
    box.textContent = '';
    if (!r) { box.hidden = true; return; }
    const steps = [];
    if (r.min < 1) steps.push(r.min);
    [1, 2, 3, 5].forEach((v) => { if (v >= r.min && v <= r.max) steps.push(v); });
    if (steps.length < 2) { box.hidden = true; return; }
    const fmt = (v) => (Math.round(v * 10) / 10) + '×';
    const mark = (now) => box.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', Math.abs(parseFloat(b.dataset.zoom) - now) < 0.05 ? 'true' : 'false'));
    steps.slice(0, 5).forEach((v) => box.append(h('button', { type: 'button', 'data-zoom': String(v), 'aria-pressed': 'false',
      'aria-label': 'Zoom ' + fmt(v), onclick: () => { setCamera({ zoom: v }).then(() => mark(v)); } }, fmt(v))));
    mark(r.value);
    box.hidden = false;
  }
  function bindPinch(cam) {
    const pts = new Map(); let start = null;
    const spread = () => { const p = [...pts.values()]; return Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y); };
    let last = 0;
    cam.addEventListener('pointerdown', (e) => {
      if (cam.classList.contains('editing') || e.pointerType !== 'touch') return;
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pts.size === 2) { const r = cameraRanges().zoom; start = r ? { d: spread(), z: r.value } : null; }
    });
    cam.addEventListener('pointermove', (e) => {
      if (!pts.has(e.pointerId)) return;
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pts.size !== 2 || !start || !start.d) return;
      const now = Date.now(); if (now - last < 80) return; last = now;
      const z = start.z * spread() / start.d;
      setCamera({ zoom: z }).then(() => { const box = $('#zoom-chips'); if (box) renderZoomChips(box, cameraRanges().zoom); });
    });
    const end = (e) => { pts.delete(e.pointerId); if (pts.size < 2) start = null; };
    cam.addEventListener('pointerup', end); cam.addEventListener('pointercancel', end);
  }

  /* The live camera frame with its long side at most `max` px, and the scan area in its pixels. */
  function grabFrame(video, max) {
    const k = Math.min(1, max / Math.max(video.videoWidth, video.videoHeight));
    const c = document.createElement('canvas');
    c.width = Math.max(1, Math.round(video.videoWidth * k)); c.height = Math.max(1, Math.round(video.videoHeight * k));
    // the page's tests draw the camera's picture here: headless Chromium's video of a canvas stream is black
    const ctx = c.getContext('2d');
    // the saturation chosen in Camera settings, as on the preview (applySaturation)
    if (PICTURES && state.saturation !== 1) ctx.filter = 'saturate(' + state.saturation + ')';
    ctx.drawImage(window.__scanFrameOverride ? window.__scanFrameOverride() : video, 0, 0, c.width, c.height);
    const cam = $('#camera');
    const g = cam ? guideRegion(video, cam) : { x: 0, y: 0, w: video.videoWidth, h: video.videoHeight };
    return { canvas: c, guide: { x: g.x * k, y: g.y * k, w: g.w * k, h: g.h * k } };
  }
  /* What is sent: the card (or the region) drawn at SEND_W × SEND_H. */
  function sendable(source, region) {
    const r = region || { x: 0, y: 0, w: source.width, h: source.height };
    const c = document.createElement('canvas'); c.width = SEND_W; c.height = SEND_H;
    const ctx = c.getContext('2d'); ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(source, r.x, r.y, r.w, r.h, 0, 0, SEND_W, SEND_H);
    return c;
  }
  const toJpeg = (canvas) => new Promise((resolve, reject) => {
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('the picture could not be prepared'))), 'image/jpeg', 0.85);
  });
  /* A picture as the request's whole body (identify, keep a miss). Errors carry the gateway's kind. */
  async function postPicture(path, blob, headers) {
    const resp = await fetch(path, { method: 'POST', credentials: 'same-origin', body: blob,
      headers: Object.assign({ 'X-CSRF-Token': cfg.csrf, 'Content-Type': blob.type || 'image/jpeg' }, headers || {}) });
    let data = null;
    try { data = await resp.json(); } catch (e) { data = { ok: false, error: 'bad_response' }; }
    if (resp.status === 401) {
      clearDrafts();
      location.href = (data && data.login) || '/login?next=/scan';
      throw new Error('signed out');
    }
    if (!resp.ok || !data.ok) {
      const err = new Error((data && data.message) || (data && data.error) || ('HTTP ' + resp.status));
      err.kind = data && data.error; throw err;
    }
    return data;
  }

  /* The card held still: its corners moved less than STEADY_SHIFT of the frame since the last look. */
  function steadyNow(corners, size) {
    const last = state.steady.corners; state.steady.corners = corners;
    if (!last || !corners) { state.steady.n = 0; return false; }
    const d = Math.max(...corners.map((p, i) => Math.hypot(p.x - last[i].x, p.y - last[i].y))) / size;
    state.steady.n = d < STEADY_SHIFT ? state.steady.n + 1 : 0;
    return state.steady.n >= 1;
  }

  function startWatching(video) {
    if (state.watching) return;
    state.watching = true;
    state.steady = { corners: null, n: 0 }; state.guesses = [];
    setStatus('');
    (async () => {
      while (state.watching && state.tab === 'camera' && video.isConnected) {
        if (!state.pending && !state.miss && !state.changing && !state.identifying && state.stream && video.videoWidth && !document.hidden
          && !($('#camera') || {}).classList.contains('editing')) {
          try { await watchFrame(video, false); } catch (e) { /* the next look tries again */ }
        }
        await sleep(WATCH_GAP_MS);
      }
      state.watching = false;
    })();
  }
  async function watchFrame(video, force) {
    const f = grabFrame(video, 1280);
    state.lastPicture = { w: f.canvas.width, h: f.canvas.height };
    const flat = flattenCard(f.canvas, f.guide);
    if (!flat) {
      state.steady = { corners: null, n: 0 };
      noCardFrame();
      if (state.noCardFrames >= NO_CARD_FRAMES) { state.holdUntilGone = false; state.guesses = []; }
      if (!force) { if (!state.holdUntilGone && !state.identifying) setStatus(''); return 'no-card'; }
      return identifyPicture(sendable(f.canvas, f.guide), null, { force: true, guide: true });
    }
    state.noCardFrames = 0;
    const steady = steadyNow(flat.corners, Math.max(f.canvas.width, f.canvas.height));
    if (!force && (state.holdUntilGone || !steady)) return 'waiting';
    return identifyPicture(sendable(flat.canvas), flat, { force });
  }

  /* Ask the gateway which card the picture shows, then settle the printing and finish, then add
     it (Add right away, sure cards only) or show it to check. */
  async function identifyPicture(canvas, flat, opts) {
    opts = opts || {};
    state.identifying = true;
    const cam = $('#camera'); if (cam) cam.classList.add('looking');
    let blob, out;
    try {
      blob = await toJpeg(canvas);
      out = await postPicture('/scan/api/identify', blob);
    } catch (err) {
      if (err && err.kind === 'busy') return 'busy';
      setStatus('Scan failed: ' + why(err));
      return 'error';
    } finally {
      state.identifying = false; if (cam) cam.classList.remove('looking');
    }
    state.stats.lookups++;
    const guess = out.card ? out.card.oracle_id : null;
    const agreed = state.guesses.length > 0 && state.guesses[state.guesses.length - 1] === guess;
    const sure = !!out.card && !!out.sure && !opts.guide;
    if (!sure && !opts.force && !agreed) {
      state.guesses.push(guess);
      if (state.guesses.length < UNSURE_LOOKS) { setStatus('Hold it still…'); return 'waiting'; }
    }
    state.guesses = [];
    state.holdUntilGone = true;
    if (!out.card) return pictureMiss(blob, flat);
    const res = await pictureResult(out, flat, sure, opts);
    if (state.tab !== 'camera') return 'gone';
    // Every card found is added at once (the owner, 2026-11-10: like TCGplayer, no tap per card); one the
    // gateway wasn't sure of, or whose printing the card couldn't settle, is marked Check, and the
    // added bar's Change fixes the printing, art, finish or count.
    const check = !sure || res.printingDoubt || !!res.note;
    return addPicture(res, check) ? (check ? 'unsure' : 'added') : 'undone';
  }

  /* The gateway's answer as a result the sheet and the list understand. Printings that share the
     artwork are told apart by the set lock, else by the set and number line read from the card
     (among those printings only, so a half-read line still picks the right one); failing both,
     the sheet asks. */
  async function pictureResult(out, flat, sure, opts) {
    const res = { card: out.card, status: sure ? 'picture' : 'picture_unsure', quantity: 1, input: {},
      picture: { similarity: out.similarity, margin: out.margin, guide: !!(opts && opts.guide) },
      others: out.others || [], sameArt: (out.same_art && out.same_art.length ? out.same_art : [out.card]),
      printingDoubt: false, note: '' };
    let info = null;
    if (res.sameArt.length > 1) {
      let pick = null;
      if (state.setLock) { const inSet = res.sameArt.filter((c) => c.set === state.setLock); if (inSet.length === 1) pick = inSet[0]; }
      if (!pick && flat && (cfg.ocr || window.__scanOcrOverride) && state.ocrState !== 'failed') {
        setStatus('Reading the set and number…');
        const region = flatInfoRegion(flat.canvas.width, flat.canvas.height);
        info = await readInfoLine(flat.canvas, region);
        pick = pickPrinting(res.sameArt, info);
        if (!pick) { info = await readInfoLine(turned(flat.canvas), region); pick = pickPrinting(res.sameArt, info); }
      }
      if (pick) res.card = pick; else res.printingDoubt = true;
    }
    if (state.setLock && res.card.set !== state.setLock) {
      res.note = 'Not a ' + state.setLock.toUpperCase() + ' printing, though the set is set to ' + state.setLock.toUpperCase() + '.';
    }
    res.foil = info && typeof info.foil === 'boolean' ? info.foil : !!state.foilDefault;
    const can = foilChoices(res.card);
    if (!can.nonfoil) res.foil = true; else if (!can.foil) res.foil = false;
    return res;
  }
  function pickPrinting(cands, info) {
    if (!info) return null;
    const num = String(info.number || '').replace(/^0+(?=\d)/, '').toLowerCase();
    const set = String(info.set || '').toLowerCase();
    const cn = (c) => String(c.collector_number || '').toLowerCase();
    const one = (list) => (list.length === 1 ? list[0] : null);
    return one(cands.filter((c) => set && num && c.set === set && cn(c) === num))
      || one(num ? cands.filter((c) => cn(c) === num) : [])
      || one(set ? cands.filter((c) => c.set === set) : []);
  }
  /* What the list keeps: the exact printing when the picture or the set and number line settled it
     (or the person chose it), else the card by name. */
  function pictureItem(res) {
    return Object.assign({}, res, { status: res.printingDoubt ? 'exact' : 'printing',
      note: res.printingDoubt ? 'found by its picture; printing not settled'
        : res.check ? 'found by its picture; check it' : 'found by its picture' });
  }
  /* Add a card found by its picture and show it in the added bar. A card the person removed with
     Undo is not added again until it has left the frame. */
  function addPicture(res, check) {
    const key = lineKey(res);
    if (key === state.rejectedKey) { setStatus('Removed ' + res.card.name + '. Move it away to add it again.'); return false; }
    state.lastAutoKey = key; state.rejectedKey = null;
    res.check = !!check;
    addItem(pictureItem(res), 1);
    state.autoAdded.push({ key, name: res.card.name, quantity: 1, at: Date.now() });
    if (state.autoAdded.length > 50) state.autoAdded.shift();
    state.lastAdded = { res, key, quantity: 1 };
    setStatus('');
    drawAdded();
    buzz(check ? [20, 40, 20] : 30);
    emit('auto-added', { name: res.card.name, card: res.card, foil: isFoil(res), total: totalCards(), worth: valueText() });
    return true;
  }
  /* The added bar under the camera: the last card added, its printing and finish, Check when it
     wants a look, Change and Undo; before the first card, what to do. */
  function drawAdded() {
    const bar = $('#added-bar'); if (!bar) return;
    const txt = bar.querySelector('.what'); const change = $('#change-card'); const undo = $('#undo-card');
    const tag = bar.querySelector('.check');
    const last = state.lastAdded;
    if (!last) {
      txt.textContent = ''; txt.append(h('span', { class: 'name', text: 'Hold a card inside the frame.' }));
      change.hidden = true; undo.hidden = true; tag.hidden = true; bar.classList.remove('has-card');
      return;
    }
    const c = last.res.card;
    txt.textContent = '';
    txt.append(h('span', { class: 'lead', text: 'Added' }), ' ', h('span', { class: 'name', text: c.name }),
      h('span', { class: 'where', text: [(c.set || '').toUpperCase() + ' ' + (c.collector_number || ''), isFoil(last.res) ? 'Foil' : ''].filter((x) => x.trim()).join(' · ') }));
    tag.hidden = !last.res.check;
    change.hidden = false; undo.hidden = false; bar.classList.add('has-card');
  }
  /* Undo from the added bar: takes the last card back off the list. */
  function undoAdded() {
    const rec = undoLastAdd();
    state.lastAdded = null;
    drawAdded();
    if (rec) setStatus('Removed ' + rec.name + '. Move it away to add it again.');
  }
  /* Change from the added bar: the card's sheet (printing, art, finish, count, or another card) over
     the page. Saving swaps the added line for the corrected one. */
  function changeAdded(edited) {
    const last = state.lastAdded; if (!last) return;
    const res = edited || Object.assign({}, last.res, { quantity: last.quantity });
    const opener = $('#change-card');
    let close = null;
    const take = () => {
      const i = state.items.findIndex((it) => lineKey(it) === last.key);
      if (i >= 0) {
        state.items[i].quantity -= last.quantity;
        if (state.items[i].quantity <= 0) state.items.splice(i, 1);
      }
      const j = state.autoAdded.map((r) => r.key).lastIndexOf(last.key);
      if (j >= 0) state.autoAdded.splice(j, 1);
    };
    const draw = () => {
      body.textContent = '';
      body.append(pictureCard(res, {
        saveLabel: 'Save', redraw: draw,
        onAdd: (q) => {
          take();
          res.check = false;
          const key = lineKey(res);
          addItem(pictureItem(res), q);
          state.autoAdded.push({ key, name: res.card.name, quantity: q, at: Date.now() });
          state.lastAdded = { res, key, quantity: q };
          drawAdded(); setStatus('Changed to ' + res.card.name + '.'); close();
        },
        onClose: () => close(),
        onPrintings: () => { close(); openPicker(res, () => changeAdded(res)); },
        onType: () => { take(); state.dirty = true; saveDraft(); renderBadge(); state.lastAdded = null; drawAdded(); close(); showTab('type', { focus: true }); },
      }));
    };
    const body = h('div', { class: 'change-body' });
    const sheet = h('div', { class: 'scan-box change-sheet', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Change this card' }, body);
    const scrim = h('div', { class: 'scan-box-scrim' }, sheet);
    const onKey = (e) => { if (e.key === 'Escape') { e.preventDefault(); close(); } };
    close = () => { scrim.remove(); document.removeEventListener('keydown', onKey); state.changing = false; if (opener && opener.isConnected) opener.focus(); };
    scrim.addEventListener('click', (e) => { if (e.target === scrim) close(); });
    document.addEventListener('keydown', onKey);
    state.changing = true;
    draw();
    root.append(scrim);
    const first = sheet.querySelector('button'); if (first) first.focus();
  }

  /* No card matched the picture. A gateway that also reads titles tries the name; failing that,
     the picture can be kept for the admin. */
  async function pictureMiss(blob, flat) {
    if (flat && cfg.ocr && state.ocrState !== 'failed') {
      const r = flatRegions(flat);
      await scanRegion(flat.canvas, r.title, r.info, flat);
      if (state.pending && state.pending.card) return 'found';
      clearResult();
    }
    state.miss = { blob, note: 'no match' };
    showMiss(state.miss);
    setStatus('No card matched this picture.');
    buzz([20, 40, 20]);
    return 'miss';
  }
  function clearResult() {
    const box = $('#result'); if (box) box.textContent = '';
    const panel = box && box.closest('.cam-panel'); if (panel) panel.classList.remove('has-result');
    state.pending = null; state.miss = null;
  }
  function showMiss(miss) {
    const box = $('#result'); if (!box) return;
    box.textContent = '';
    const panel = box.closest('.cam-panel'); if (panel) panel.classList.add('has-result');
    const url = URL.createObjectURL(miss.blob);
    const said = h('p', { class: 'muted kept', role: 'status' });
    const keep = h('button', { type: 'button', class: 'secondary', id: 'keep-miss', onclick: async () => {
      keep.disabled = true; said.textContent = 'Keeping the picture…';
      try {
        await postPicture('/scan/api/miss', miss.blob, { 'X-Scan-Note': miss.note || '' });
        keep.hidden = true;
        said.textContent = cfg.admin ? 'Kept. You can see it under Admin › Card scanner.' : 'Kept for the gateway’s admin, who can see why it was missed.';
      } catch (err) { keep.disabled = false; said.textContent = 'Could not keep the picture: ' + why(err); }
    } }, 'Keep this picture for the admin');
    const again = h('button', { type: 'button', class: 'add', onclick: () => { clearResult(); state.holdUntilGone = false; setStatus(''); } }, 'Try again');
    const typeIt = h('button', { type: 'button', class: 'secondary', onclick: () => { clearResult(); showTab('type', { focus: true }); } }, 'Type the name');
    box.append(h('div', { class: 'card result is-not_found', id: 'miss' },
      h('img', { src: url, alt: 'The picture that was looked at', onload: () => setTimeout(() => URL.revokeObjectURL(url), 1000) }),
      h('div', { class: 'meta' }, h('h3', { text: 'No card found' }),
        h('p', { class: 'muted', text: 'Hold the card flat inside the frame, out of glare, and try again, or type its name.' }),
        h('div', { class: 'actions' }, again, typeIt, keep), said)));
    if (box.scrollIntoView) box.scrollIntoView({ block: 'nearest' });
  }

  // ------------------------------------------------------- continuous scan
  /* Confidence tiers. 'certain': two signals agree on the card (the title and the collector
     line, status 'printing'), or the title alone names a card that begins no other card's name
     (a title cut short by the strip could not have been that card), and the title was read cleanly
     (OCR confidence known and at or above auto_add_confidence, no glare). It is added without a
     tap. 'unsure': a card was found but something was shaky, so it waits for a tap. 'failed': no
     card; the read goes to the unidentified list for later. Never certain: a read of the dashed box
     without a card outline (it may not be a card), and a card from another set than the one asked
     for. The set comes from the collector line or the set lock; a card outside it means the line
     was misread (an info strip read "FERC" for FRC, say, which no set is called) or the lock does
     not fit, and with the line its foil star is in doubt too, so the person checks. */
  async function tierOf(res) {
    if (!res || !res.card) return 'failed';
    const ocr = res.ocr || {};
    if (ocr.guide) return 'unsure';
    const asked = String((res.input && res.input.set) || '').toLowerCase();
    if (asked && String(res.card.set || '').toLowerCase() !== asked) return 'unsure';
    const clean = ocr.confidence != null && ocr.confidence >= T.auto_add_confidence && !(ocr.glare >= T.glare_ratio);
    if (!clean || res.conflict || (res.art && res.art.status === 'mismatch')) return 'unsure';
    if (res.status === 'printing') return 'certain';
    if (res.status === 'exact' && await nameIsComplete(res.card.name)) return 'certain';
    return 'unsure';
  }
  /* True when no other card's name begins with this one ("Sol Ring" yes; "Mountain" no, because
     of Mountain Goat), so a clean read of it cannot be a longer name cut short. One cached
     autocomplete lookup per distinct name. Fails closed: an exact-matched name always completes
     to itself, so a list without it (empty on an error, or a query the server declined) means the
     check did not happen, and that answer is not cached. */
  const completeNames = new Map();
  async function nameIsComplete(name) {
    const key = name.toLowerCase();
    if (completeNames.has(key)) return completeNames.get(key);
    const norm = (s) => s.split('//')[0].toLowerCase().replace(/[^a-z0-9]/g, '');
    let names;
    try { names = (await api('/scan/api/search?q=' + encodeURIComponent(name), 'GET')).names || []; }
    catch (e) { return false; }
    if (!names.some((n) => norm(n) === norm(name))) return false;
    const ok = names.every((n) => norm(n) === norm(name) || !norm(n).startsWith(norm(name)));
    completeNames.set(key, ok);
    return ok;
  }
  const emit = (name, detail) => document.dispatchEvent(new CustomEvent('scan:' + name, { detail }));

  /* A continuous frame with no card outline: after a few in a row the card has left the frame,
     so the same card may be added again and an undone card may come back. */
  const NO_CARD_FRAMES = 3;
  function noCardFrame() {
    state.noCardFrames++;
    if (state.noCardFrames >= NO_CARD_FRAMES) { state.lastAutoKey = null; state.rejectedKey = null; }
  }

  /* Auto with no card outline in the frame. The outline is what makes a read safe to add on its
     own, so the first frames without one read nothing (the card may still be on its way in). After
     GUIDE_READ_FRAMES of them in a row, and every GUIDE_READ_FRAMES after that, the dashed box is
     read as it is, as the shutter does: a dark mat, a black-bordered card or a busy table can hide
     the edges of a card that is there. A card found that way is only ever offered for a tap, never
     added on its own (tierOf), and not offered again until the box has read something else or
     nothing; a read that places no card is let go, never kept in the unidentified list (the frame
     may hold no card at all). guide: the dashed card frame in the source's pixels. Returns 'read'
     when the box placed a card (offered, or the one already offered), else 'no-card'. The Android
     app's glue (ScanGlue.kt) calls it for each photo without an outline. */
  const GUIDE_READ_FRAMES = 4;
  const NO_EDGES_HINT = 'Can’t find the card’s edges or a name in the dashed box. Lay the card on a plain background that contrasts with its border (a light one for a black-bordered card), or tap the shutter.';
  let guideOutcome = null; // what the last read of the dashed box came to: 'offered', 'still' or null
  function guideNothing() { state.lastGuideKey = null; guideOutcome = null; setStatus(NO_EDGES_HINT); }
  async function noOutlineFrame(source, guide) {
    noCardFrame();
    const n = state.noCardFrames;
    if (n < GUIDE_READ_FRAMES || n % GUIDE_READ_FRAMES !== 0) return 'no-card';
    guideOutcome = null;
    if (state.ocrState === 'missing' || state.ocrState === 'failed') { guideNothing(); return 'no-card'; }
    await scanRegion(source, guideTitleRegion(guide), infoRegionOf(guide.x, guide.y, guide.w, guide.h), null, null, { guide: true });
    return guideOutcome ? 'read' : 'no-card';
  }

  function keepUnidentified(res, glareHint) {
    const ocr = res.ocr || {};
    const last = state.unidentified[state.unidentified.length - 1];
    // One shaky card held for a few seconds reads the same rubbish frame after frame: keep it once.
    if (!(last && last.text === (ocr.text || ''))) {
      state.unidentified.push({ text: ocr.text || '', info: ocr.info || null, strip: ocr.strip || null, at: Date.now(),
        suggestions: res.suggestions || [] });
    }
    if (state.unidentified.length > 50) state.unidentified.shift();
    setStatus('Could not place “' + (ocr.text || '?') + '”; kept in the unidentified list.' + (glareHint || ''));
    emit('unidentified', { text: ocr.text || '', count: state.unidentified.length });
  }

  async function handleContinuous(res, glareHint) {
    if (res.ocr && res.ocr.guide) { offerGuideRead(res, glareHint); return; }
    state.noCardFrames = 0; // a frame with a title read had a card in it
    state.lastGuideKey = null;
    const tier = await tierOf(res);
    if (tier === 'certain') {
      const key = lineKey(res);
      if (key === state.lastAutoKey) { setStatus('Still ' + res.card.name + '. Show the next card.'); return; }
      if (key === state.rejectedKey) { setStatus('Removed ' + res.card.name + '. Move it away to add it again.'); return; }
      state.lastAutoKey = key; state.rejectedKey = null;
      addItem(res, 1);
      state.autoAdded.push({ key, name: res.card.name, quantity: 1, at: Date.now() });
      if (state.autoAdded.length > 50) state.autoAdded.shift();
      const where = res.card.set ? ' (' + res.card.set.toUpperCase() + ' ' + res.card.collector_number + ')' : '';
      setStatus('Added ' + res.card.name + where + '. Next card, or undo.');
      buzz(30);
      emit('auto-added', { name: res.card.name, card: res.card, foil: isFoil(res), total: totalCards(), worth: valueText() });
      return;
    }
    // An unsure or failed frame leaves the dedupe keys alone: a blurry frame of the card that was
    // just added must not let the next sharp frame add it again.
    if (tier === 'unsure') {
      state.pending = res; showResult(res);
      setStatus('Not sure: check this one. Tap Add, or pick another card.' + (glareHint || ''));
      buzz([20, 40, 20]);
      emit('unsure', { name: res.card.name, status: res.status });
      return;
    }
    keepUnidentified(res, glareHint);
  }

  /* A card read from the dashed box without an outline: offered for a tap once (see noOutlineFrame). */
  function offerGuideRead(res, glareHint) {
    if (!res.card) { guideNothing(); return; }
    const key = lineKey(res);
    if (key === state.lastGuideKey) {
      guideOutcome = 'still';
      setStatus('Still ' + res.card.name + '. Show the next card.');
      return;
    }
    state.lastGuideKey = key; guideOutcome = 'offered';
    state.pending = res; showResult(res);
    setStatus('Can’t find the card’s edges, so this was read from the dashed box. Check it: tap Add, or pick another card.' + (glareHint || ''));
    buzz([20, 40, 20]);
    emit('unsure', { name: res.card.name, status: res.status, guide: true });
  }

  /* Undo the last automatic add: one copy comes off that line (the line goes when it reaches 0),
     and that card is not added again until it has left the frame or the user taps Add. */
  function undoLastAdd() {
    const rec = state.autoAdded.pop();
    if (!rec) return null;
    const i = state.items.findIndex((it) => lineKey(it) === rec.key);
    if (i >= 0) {
      state.items[i].quantity -= rec.quantity;
      if (state.items[i].quantity <= 0) state.items.splice(i, 1);
      state.dirty = true; saveDraft(); renderBadge();
    }
    if (state.lastAutoKey === rec.key) state.lastAutoKey = null;
    state.rejectedKey = rec.key;
    setStatus('Removed ' + rec.name + '. Move it away to add it again.');
    emit('undo', { name: rec.name, total: totalCards(), worth: valueText() });
    return rec;
  }

  const FRAME_GAP_MS = 500; // pause between frames so the phone keeps up and the preview stays smooth
  async function continuousLoop(video) {
    while (state.continuous && state.tab === 'camera') {
      if (!state.pending && !state.scanning && state.stream && video.videoWidth) {
        state.scanning = true;
        try { await captureFrame(video); } catch (e) { /* captureFrame reports its own errors */ }
        state.scanning = false;
      }
      await sleep(FRAME_GAP_MS);
    }
    state.continuous = false;
  }
  function startContinuous() {
    const video = root.querySelector('video');
    if (state.continuous || !video) return false;
    state.continuous = true; state.lastAutoKey = null; state.rejectedKey = null; state.noCardFrames = 0; state.lastRead = null;
    state.lastGuideKey = null;
    emit('continuous', { on: true });
    setStatus('Scanning. Hold each card in the frame until it is added.');
    continuousLoop(video);
    return true;
  }
  function stopContinuous() {
    if (!state.continuous) return;
    state.continuous = false;
    emit('continuous', { on: false });
    setStatus('Stopped. Tap Scan for one card at a time.');
  }

  function showResult(res) {
    const box = $('#result'); if (!box) return;
    box.textContent = '';
    // While a match waits for a decision the preview shrinks (CSS) so the result sits above the controls.
    const panel = box.closest('.cam-panel');
    const clear = () => { box.textContent = ''; if (panel) panel.classList.remove('has-result'); };
    if (panel) panel.classList.add('has-result');
    if (res.picture) {
      box.append(pictureCard(res, {
        onAdd: (q) => { addItem(pictureItem(res), q); state.pending = null; clear(); setStatus('Added. Show the next card.'); buzz(30); },
        onClose: () => { state.pending = null; clear(); setStatus(''); },
        onType: () => { state.pending = null; clear(); showTab('type', { focus: true }); } }));
      if (box.scrollIntoView) box.scrollIntoView({ block: 'nearest' });
      return;
    }
    box.append(resultCard(res, { onAdd: (q) => { addItem(res, q); state.pending = null; clear(); setStatus('Added. Next card.'); },
      onOther: () => { state.pending = null; clear(); showTab('type'); const inp = $('#type-input'); if (inp) { inp.value = (res.ocr && res.ocr.text) || (res.input && res.input.name) || ''; inp.dispatchEvent(new Event('input')); inp.focus(); } } }));
    if (box.scrollIntoView) box.scrollIntoView({ block: 'nearest' });
  }

  // a card's type and set as the site's facts line (ui.facts): the dot between them goes with the
  // set to the next line, never alone at a line's end or start, and a narrow card (200% text on a
  // 344 px phone) wraps it instead of scrolling sideways (loop pass 4)
  function factsLine(parts) {
    const kept = parts.filter(Boolean);
    return h('div', { class: 'muted' }, h('span', { class: 'ui-dots-w' },
      h('span', { class: 'tx ui-dots balanced' }, ...kept.map((p) => h('span', { text: p })))));
  }

  function resultCard(res, handlers) {
    const card = res.card;
    const qty = h('input', { type: 'number', min: '1', max: '999', value: String(res.quantity || 1), 'aria-label': 'Quantity' });
    const stepper = stepperFor(qty);
    const meta = h('div', { class: 'meta' });
    if (card) {
      meta.append(h('h3', { text: card.name }),
        factsLine([card.type_line, card.set_name]),
        printingLine(card, res.foil != null ? res.foil : scanOpts.foil(),
          () => openPicker(res)));
    } else {
      meta.append(h('h3', { text: 'No match' }));
    }
    meta.append(h('div', { class: 'status status-' + res.status, text: statusLabel(res) }));
    // A note the status label does not already carry, such as "unknown set code, matched by name".
    if (res.note && res.status !== 'fuzzy' && res.status !== 'not_found') meta.append(h('div', { class: 'note', text: res.note }));
    if (res.ocr && res.ocr.guide) meta.append(h('div', { class: 'note', text: 'Read from the dashed box: the card’s edges were not found. Check the name, printing and foil before adding.' }));
    if (res.ocr) meta.append(h('div', { class: 'ocr', text: 'read: ' + res.ocr.text + (res.ocr.confidence != null ? ' (' + Math.round(res.ocr.confidence) + '%)' : '') }));
    if (res.art && res.art.note && res.status !== 'fuzzy') meta.append(h('div', { class: 'muted art-note', text: 'Artwork: ' + res.art.note }));
    if (res.suggestions && res.suggestions.length) {
      const chips = h('div', { class: 'chips' });
      res.suggestions.forEach((name) => chips.append(h('button', { class: 'secondary', onclick: () => pickName(name) }, name)));
      meta.append(h('div', { class: 'suggest-label', text: 'Did you mean:' }), chips);
    }
    const actions = h('div', { class: 'actions' });
    // Add is plain: the page's one orange button is the capture button (the list's Save scan on its tab).
    if (card) actions.append(stepper, h('button', { class: 'add', onclick: () => handlers.onAdd(parseInt(qty.value, 10) || 1) }, 'Add'));
    actions.append(h('button', { class: 'secondary', onclick: handlers.onOther }, card ? 'Not this card' : 'Type the name'));
    meta.append(actions);
    const wrap = h('div', { class: 'card result is-' + res.status });
    if (card && card.image_small) wrap.append(h('img', { src: card.image_small, alt: '' }));
    wrap.append(meta);
    return wrap;
  }
  /* The check sheet for a card found by its picture: the card, its printing (with the printings
     that share its artwork one tap away, and every other printing behind "Other printings"), the
     finish, the quantity, Add, and Not this card (the next closest cards, or type the name). */
  function pictureCard(res, handlers) {
    const card = res.card;
    const redraw = handlers.redraw || (() => showResult(res));
    const printings = handlers.onPrintings || (() => openPicker(res));
    const qty = h('input', { type: 'number', min: '1', max: '999', value: String(res.quantity || 1), 'aria-label': 'Quantity',
      onchange: () => { res.quantity = Math.max(1, Math.min(999, parseInt(qty.value, 10) || 1)); } });
    const stepper = stepperFor(qty, (v) => { res.quantity = v; });
    const meta = h('div', { class: 'meta' },
      h('h3', { text: card.name }),
      factsLine([card.type_line, card.set_name]),
      h('div', { class: 'status status-' + res.status, text: statusLabel(res) }));
    if (res.note) meta.append(h('div', { class: 'note', text: res.note }));
    // Printing: the set and number Add records; "Other printings" opens every printing.
    const printRow = h('div', { class: 'sheet-row printing' }, h('span', { class: 'lbl', text: 'Printing' }),
      h('span', { class: 'setcode', text: (card.set || '').toUpperCase() + ' ' + (card.collector_number || '') }),
      h('button', { type: 'button', class: 'printings', onclick: printings }, 'Other printings'));
    meta.append(printRow);
    if (res.sameArt && res.sameArt.length > 1) {
      if (res.printingDoubt) meta.append(h('div', { class: 'note', text: 'These printings share this artwork. Tap yours (its set and number are at the bottom left of the card).' }));
      const chips = h('div', { class: 'chips same-art', role: 'group', 'aria-label': 'Printings with this artwork' });
      res.sameArt.forEach((c) => chips.append(h('button', { type: 'button', class: 'secondary',
        'aria-pressed': !res.printingDoubt && c.scryfall_id === card.scryfall_id ? 'true' : 'false',
        title: [c.set_name, c.released_at ? String(c.released_at).slice(0, 4) : ''].filter(Boolean).join(', '),
        onclick: () => { res.card = c; res.printingDoubt = false; const can = foilChoices(c);
          if (!can.nonfoil) res.foil = true; else if (!can.foil) res.foil = false; redraw(); } },
        (c.set || '').toUpperCase() + ' ' + (c.collector_number || ''))));
      meta.append(chips);
    }
    // Finish: one switch of two; a printing made in one finish only shows that one.
    const can = foilChoices(card);
    const fin = h('div', { class: 'hubseg finish', role: 'radiogroup', 'aria-label': 'Finish' });
    [['nonfoil', 'Non-foil', false], ['foil', 'Foil', true]].forEach(([k, label, on]) => {
      fin.append(h('button', { type: 'button', role: 'radio', 'data-finish': k, 'aria-checked': isFoil(res) === on ? 'true' : 'false',
        disabled: on ? !can.foil : !can.nonfoil, onclick: () => { res.foil = on; redraw(); } }, label));
    });
    meta.append(h('div', { class: 'sheet-row' }, h('span', { class: 'lbl', text: 'Finish' }), fin));
    const price = linePrice({ card, foil: res.foil, quantity: 1 });
    if (price != null) {
      let money = '';
      try { money = new Intl.NumberFormat(undefined, { style: 'currency', currency: 'USD' }).format(price); } catch (e) { money = ''; }
      if (money) meta.append(h('div', { class: 'muted price', text: money + ' each (Scryfall)' }));
    }
    const others = h('div', { class: 'others', hidden: true },
      h('div', { class: 'suggest-label', text: 'Is it one of these?' }));
    const otherChips = h('div', { class: 'chips' });
    (res.others || []).forEach((o) => otherChips.append(h('button', { type: 'button', class: 'secondary', onclick: () => {
      res.card = o; res.sameArt = [o]; res.printingDoubt = false; res.status = 'picture_choice'; res.note = '';
      const c2 = foilChoices(o); if (!c2.nonfoil) res.foil = true; else if (!c2.foil) res.foil = false;
      redraw();
    } }, o.name + (o.set ? ' (' + o.set.toUpperCase() + ')' : ''))));
    otherChips.append(h('button', { type: 'button', class: 'typebtn', onclick: handlers.onType }, 'Type the name'));
    others.append(otherChips);
    const notThis = h('button', { type: 'button', class: 'secondary', 'aria-expanded': 'false', onclick: () => {
      others.hidden = !others.hidden; notThis.setAttribute('aria-expanded', others.hidden ? 'false' : 'true');
    } }, 'Not this card');
    const closeLabel = handlers.saveLabel ? 'Close without changing' : 'Close without adding';
    const close = h('button', { type: 'button', class: 'close', 'aria-label': closeLabel, title: closeLabel, onclick: handlers.onClose }, icon('x'));
    meta.append(h('div', { class: 'sheet-row' }, h('span', { class: 'lbl', text: 'Quantity' }), stepper),
      h('div', { class: 'actions' }, h('button', { class: 'add', id: 'add-card', onclick: () => handlers.onAdd(parseInt(qty.value, 10) || 1) },
        handlers.saveLabel || (res.printingDoubt ? 'Add by name' : 'Add')), notThis), others);
    const wrap = h('div', { class: 'card result found is-' + res.status, id: 'found' }, close);
    if (card.image_small) wrap.append(h('img', { src: card.image_small, alt: '' }));
    wrap.append(meta);
    return wrap;
  }

  /* "CMR 472" and a foil mark: the exact printing that Add will record. */
  function printingLine(card, foil, onChange) {
    const line = h('div', { class: 'printing' });
    if (card && card.set) line.append(h('span', { class: 'setcode', text: card.set.toUpperCase() + ' ' + (card.collector_number || '') }));
    if (foil) line.append(h('span', { class: 'foil', text: 'Foil' }));
    if (card && onChange) line.append(h('button', { type: 'button', class: 'printings', onclick: onChange }, 'Other printings'));
    return line;
  }

  // ------------------------------------------------------- printing picker
  /* The picker is DOM only. The data and the edits come from the scan hooks on window.__scan (PR D):
     loadPrints(oracleId) lists every printing newest first; choosePrinting(target, print) re-points the
     pending result or a list item; setFoil(target, on) and foilChoices(card) handle the finish. */
  const hooks = () => window.__scan || {};
  const FINISH_LABEL = { nonfoil: 'Normal', foil: 'Foil', etched: 'Etched' };
  let pickerKeys = null;   // the open sheet's Escape handler, removed however the sheet closes
  let pickerOpener = null; // the element that opened the sheet, given focus back when it closes
  function closePicker() {
    const el = $('#picker'); if (el) el.remove();
    document.body.classList.remove('picker-open');
    if (pickerKeys) { document.removeEventListener('keydown', pickerKeys); pickerKeys = null; }
    if (pickerOpener && pickerOpener.isConnected) { try { pickerOpener.focus(); } catch (e) { /* ignore */ } }
    pickerOpener = null;
  }
  /* A sheet listing every printing as a tile with its picture, set, number, year and finishes. The current
     printing is marked; tapping a tile records it with the foil switch's setting and closes the sheet.
     target is the pending result (state.pending) or the list item (state.items[i]). */
  // The card size S / M / L (R-175): the same switch as every list of card pictures; static/prefs.js
  // presses it, applies it on <html data-card-size> and keeps the choice on the account.
  function sizeSwitch() {
    const now = document.documentElement.getAttribute('data-card-size') || 'm';
    const seg = h('span', { class: 'sizeseg', role: 'group', 'aria-label': 'Card size' });
    for (const [k, label] of [['s', 'Small'], ['m', 'Medium'], ['l', 'Large']]) {
      seg.append(h('button', { type: 'button', 'data-card-size-set': k, 'aria-pressed': k === now ? 'true' : 'false',
        'aria-label': label + ' cards', title: label + ' cards' }, k.toUpperCase()));
    }
    return h('div', { class: 'cardsize' }, h('span', { class: 'lbl', 'aria-hidden': 'true', text: 'Card size' }), seg);
  }

  async function openPicker(target, after) {
    closePicker();
    pickerOpener = document.activeElement;
    const card = (target && target.card) || {};
    let foil = !!(target && target.foil);
    const grid = h('div', { class: 'tiles', role: 'listbox', 'aria-label': 'Printings of ' + (card.name || 'this card') });
    const status = h('p', { class: 'muted pick-status', text: 'Loading printings…' });
    const filter = h('input', { type: 'search', id: 'pick-filter', placeholder: 'Filter by set code or name', autocomplete: 'off', 'aria-label': 'Filter printings' });
    const foilSw = h('button', { type: 'button', class: 'switch ui-chip', role: 'switch', 'aria-checked': foil ? 'true' : 'false',
      onclick: () => { foil = !foil; foilSw.setAttribute('aria-checked', foil ? 'true' : 'false'); } },
      'Foil');
    const close = h('button', { type: 'button', class: 'close', 'aria-label': 'Close', title: 'Close', onclick: closePicker }, icon('x'));
    const sheet = h('div', { class: 'sheet', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Choose a printing' },
      h('div', { class: 'sheet-head' }, h('div', { class: 'ttl' }, h('h3', { text: 'Choose a printing' }), h('div', { class: 'muted', text: card.name || '' })), close),
      h('div', { class: 'sheet-tools' }, filter, foilSw, sizeSwitch()), status, h('div', { class: 'sheet-body' }, grid));
    const wrap = h('div', { id: 'picker', class: 'picker', onclick: (e) => { if (e.target === wrap) closePicker(); } }, sheet);
    root.append(wrap); document.body.classList.add('picker-open');
    pickerKeys = (e) => { if (e.key === 'Escape') closePicker(); };
    document.addEventListener('keydown', pickerKeys);
    filter.focus();
    let all = [];
    const choose = (p) => {
      const hk = hooks();
      if (!hk.choosePrinting) { status.textContent = 'Could not switch to that printing.'; return; }
      // The finish is settled before the printing is swapped, so choosePrinting merges lines (once) with the
      // finish the user chose: the switch where the printing offers both, otherwise its only finish.
      const can = (hk.foilChoices && hk.foilChoices(p)) || { foil: (p.finishes || []).some((f) => f !== 'nonfoil'), nonfoil: (p.finishes || ['nonfoil']).includes('nonfoil') };
      const was = target.foil;
      target.foil = can.foil && can.nonfoil ? foil : !!can.foil && !can.nonfoil;
      if (!hk.choosePrinting(target, p)) { target.foil = was; status.textContent = 'Could not switch to that printing.'; return; }
      if (target.picture) { target.status = 'picture_choice'; target.printingDoubt = false; target.note = ''; }
      closePicker();
      if (after) after(p);
      else if (target === state.pending) { showResult(target); setStatus('Printing set to ' + (p.set || '').toUpperCase() + ' ' + (p.collector_number || '') + '.'); }
      else showTab('list');
    };
    const draw = () => {
      grid.textContent = '';
      const q = filter.value.trim().toLowerCase();
      const shown = all.filter((p) => !q || (p.set || '').toLowerCase().includes(q) || (p.set_name || '').toLowerCase().includes(q)
        || String(p.collector_number || '').toLowerCase() === q);
      shown.forEach((p) => {
        const current = p.scryfall_id === card.scryfall_id;
        const year = p.released_at ? String(p.released_at).slice(0, 4) : '';
        // A div, not a button: Chromium does not grow a flex-column button around its picture.
        const tile = h('div', { class: 'tile' + (current ? ' current' : ''), role: 'option', tabindex: '0',
          'aria-selected': current ? 'true' : 'false', onclick: () => choose(p),
          onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); choose(p); } } },
          h('span', { class: 'pic' }, p.image_small ? h('img', { src: p.image_small, alt: '', loading: 'lazy' }) : h('span', { class: 'thumb' }),
            current ? h('span', { class: 'tag now', text: 'Current' }) : null),
          h('span', { class: 'setcode', text: (p.set || '').toUpperCase() + ' ' + (p.collector_number || '') }),
          h('span', { class: 'setname', text: p.set_name || '' }),
          h('span', { class: 'fin' }, year ? h('span', { class: 'year', text: year }) : null,
            ...(p.finishes || []).map((f) => h('span', { class: 'chip ' + f, text: FINISH_LABEL[f] || f }))));
        grid.append(tile);
      });
      status.textContent = all.length ? (shown.length + ' of ' + all.length + ' printings' + (q ? ' match' : '')) : 'No other printings found.';
    };
    filter.addEventListener('input', draw);
    try {
      const hk = hooks();
      if (!hk.loadPrints) throw new Error('printings are not available in this version');
      all = await hk.loadPrints(card.oracle_id); draw();
    } catch (err) { status.textContent = 'Could not load printings: ' + why(err); }
  }
  function statusLabel(res) {
    return { picture: 'Found by its picture', picture_unsure: 'Best match: check it', picture_choice: 'Chosen by hand',
      exact: 'Exact match', printing: 'Matched by set and number', fuzzy: 'Closest match' + (res.note ? ': ' + res.note : ''),
      ambiguous: 'Several cards match', not_found: 'Not found' + (res.note ? ': ' + res.note : ''),
      deferred: 'Not looked up yet' + (res.note ? ': ' + res.note : ''), error: 'Error',
      conflict: 'The set and number are a different card' + (res.note ? ': ' + res.note : '') }[res.status] || res.status;
  }

  /* A number field with a big minus and plus button either side (44px targets). */
  function stepperFor(input, onChange) {
    const clamp = (v) => Math.max(1, Math.min(999, v));
    const set = (v) => { input.value = String(clamp(v)); if (onChange) onChange(clamp(v)); };
    return h('div', { class: 'stepper', role: 'group', 'aria-label': 'Quantity' },
      h('button', { type: 'button', class: 'minus', 'aria-label': 'fewer', onclick: () => set((parseInt(input.value, 10) || 1) - 1) }, '−'),
      input,
      h('button', { type: 'button', class: 'plus', 'aria-label': 'more', onclick: () => set((parseInt(input.value, 10) || 1) + 1) }, '+'));
  }

  async function pickName(name) {
    const out = await api('/scan/api/resolve', 'POST', { cards: [{ name }] });
    const res = out.cards[0];
    if (state.tab === 'camera') { state.pending = res; showResult(res); }
    else showTypeResult(res);
  }

  // ------------------------------------------------------------------- type
  function renderType(panel) {
    const input = h('input', { type: 'search', id: 'type-input', placeholder: 'Card name…', autocomplete: 'off', autocapitalize: 'words' });
    const list = h('ul', { class: 'hidden', role: 'listbox' });
    const suggest = h('div', { class: 'suggest' }, input, list);
    let timer = null, selected = -1, names = [];
    const renderList = () => {
      list.textContent = ''; list.classList.toggle('hidden', names.length === 0);
      names.forEach((n, i) => list.append(h('li', { role: 'option', 'aria-selected': String(i === selected), onmousedown: (e) => { e.preventDefault(); choose(n); } }, n)));
    };
    const choose = (name) => { input.value = name; names = []; renderList(); lookup(name); };
    const lookup = async (name) => {
      if (!name.trim()) return;
      const box = $('#type-result'); box.textContent = 'Looking up…';
      try { const out = await api('/scan/api/resolve', 'POST', { cards: [{ name: name.trim() }] }); showTypeResult(out.cards[0]); }
      catch (err) { box.textContent = 'Lookup failed: ' + why(err); }
    };
    input.addEventListener('input', () => {
      clearTimeout(timer); const q = input.value.trim(); selected = -1;
      if (q.length < 2) { names = []; renderList(); return; }
      timer = setTimeout(async () => {
        try { const out = await api('/scan/api/search?q=' + encodeURIComponent(q)); if (input.value.trim() === q) { names = out.names.slice(0, 8); renderList(); } }
        catch (e) { /* ignore */ }
      }, 180);
    });
    input.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown') { selected = Math.min(names.length - 1, selected + 1); renderList(); e.preventDefault(); }
      else if (e.key === 'ArrowUp') { selected = Math.max(-1, selected - 1); renderList(); e.preventDefault(); }
      else if (e.key === 'Enter') { e.preventDefault(); if (selected >= 0) choose(names[selected]); else { names = []; renderList(); lookup(input.value); } }
      else if (e.key === 'Escape') { names = []; renderList(); }
    });
    input.addEventListener('blur', () => setTimeout(() => { names = []; renderList(); }, 150));
    const ta = h('textarea', { id: 'paste-input', placeholder: 'Or paste a list, one card per line:\n2 Sol Ring (CMR) 472\n1 Aesi, Tyrant of Gyre Strait' });
    // The Type tab's one orange button: a result's Add is plain.
    const pasteBtn = h('button', { class: 'primary', onclick: async () => {
      const text = ta.value.trim(); if (!text) return;
      const lines = text.split(/\r?\n/).filter((l) => l.trim());
      const box = $('#type-result'); box.textContent = 'Resolving ' + lines.length + ' lines…';
      try {
        const out = await api('/scan/api/resolve', 'POST', { cards: lines });
        let added = 0; const review = [];
        out.cards.forEach((r) => { if (r.card && (r.status === 'exact' || r.status === 'printing')) { addItem(r); added++; } else review.push(r); });
        box.textContent = '';
        const deferred = out.deferred || 0;
        box.append(h('div', { class: 'notice ' + (deferred ? 'warn' : 'ok'), text: 'Added ' + added + ' line' + (added === 1 ? '' : 's') + ' to the list.' + (review.length ? ' ' + review.length + ' need a decision:' : '') + (deferred ? ' ' + out.message : '') }));
        review.forEach((r) => box.append(resultCard(r, { onAdd: (q) => { addItem(r, q); box.textContent = 'Added.'; }, onOther: () => { input.value = (r.input && r.input.name) || ''; input.focus(); } })));
        if (added && !review.length) ta.value = '';
      } catch (err) { box.textContent = 'Resolve failed: ' + why(err); }
    } }, 'Resolve list');
    pasteBtn.classList.add('primary');
    panel.append(h('div', { class: 'card' }, h('label', { for: 'type-input', text: 'Type a card name' }), suggest,
      h('div', { class: 'muted', text: 'Suggestions appear as you type; Enter looks the name up.' })),
      h('div', { id: 'type-result' }),
      h('div', { class: 'card' }, h('label', { for: 'paste-input', text: 'Paste a decklist' }), ta, pasteBtn));
  }
  function showTypeResult(res) {
    const box = $('#type-result'); if (!box) return;
    box.textContent = '';
    box.append(resultCard(res, { onAdd: (q) => { addItem(res, q); box.textContent = ''; box.append(h('div', { class: 'notice ok', text: 'Added ' + q + ' × ' + res.card.name + '.' })); const i = $('#type-input'); if (i) { i.value = ''; i.focus(); } },
      onOther: () => { const i = $('#type-input'); if (i) i.focus(); } }));
  }

  // -------------------------------------------------------------- row menus
  /* The list's cards and the saved scans each have a menu, in the site's look (the shared .menu
     panel, a bottom sheet on phones): it opens on a right-click, a press and hold, the ⋮ button
     or Shift+F10 / the ContextMenu key on a focused row; Escape, a press outside, scrolling and
     the phone's Back button close it, and focus goes back to where it came from. The ways in are
     static/cardmenu.js's (the site's), the menu itself is this page's. */
  let menu = null, menuScrim = null, menuBack = null, menuPushed = false, ignorePop = false, menuOpenedAt = 0;
  const phone = () => window.matchMedia('(max-width:599.98px)').matches;
  function closeMenu(focusBack, fromHistory) {
    if (!menu) return;
    const m = menu, back = menuBack;
    menu = null; menuBack = null;
    m.remove();
    if (menuScrim) { menuScrim.remove(); menuScrim = null; }
    if (menuPushed && !fromHistory) {
      // going back over the menu's entry fires popstate later; that one is ours, not a Back press
      menuPushed = false; ignorePop = true;
      try { history.back(); } catch (e) { ignorePop = false; }
    }
    menuPushed = false;
    // focusBack: the element, or a function finding it now (the row may have been redrawn meanwhile)
    const el = typeof back === 'function' ? back() : back;
    if (focusBack && el && el.isConnected) { try { el.focus(); } catch (e) { /* ignore */ } }
  }
  /* spec: {name, items: [{text, icon, onClick, danger, href, ext} | {qty: {get, set}} | 'sep'], focusBack} */
  function openMenu(spec, x, y) {
    closeMenu(false);
    const m = h('div', { class: 'menu ctxmenu cs-menu scan-menu', role: 'menu', 'aria-label': spec.label || spec.name });
    m.append(h('div', { class: 'head', text: spec.name }));
    spec.items.forEach((it) => {
      if (it === 'sep') { m.append(h('div', { class: 'sep' })); return; }
      if (it.qty) {
        const n = h('b', { text: String(it.qty.get()) });
        const step = (d) => { const v = Math.max(1, Math.min(999, it.qty.get() + d)); it.qty.set(v); n.textContent = String(v); };
        m.append(h('div', { class: 'qty' }, h('span', { text: 'Quantity' }),
          h('button', { type: 'button', role: 'menuitem', 'aria-label': 'One fewer', onclick: () => step(-1) }, icon('minus')), n,
          h('button', { type: 'button', role: 'menuitem', 'aria-label': 'One more', onclick: () => step(1) }, icon('plus'))));
        return;
      }
      if (it.href) {
        m.append(h('a', { role: 'menuitem', href: it.href, target: it.ext ? '_blank' : null, rel: it.ext ? 'noreferrer noopener' : null,
          onclick: () => closeMenu(false) }, icon(it.icon), it.text));
        return;
      }
      m.append(h('button', { type: 'button', role: 'menuitem', class: it.danger ? 'danger' : null,
        onclick: (e) => { e.preventDefault(); closeMenu(!!it.focusBack); it.onClick(); } }, icon(it.icon), it.text));
    });
    m.addEventListener('keydown', (e) => {
      const items = Array.from(m.querySelectorAll('[role=menuitem]:not([disabled])'));
      const i = items.indexOf(document.activeElement);
      if (e.key === 'Escape') { e.preventDefault(); closeMenu(true); }
      else if (e.key === 'ArrowDown') { e.preventDefault(); (items[i + 1] || items[0]).focus(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); (items[i - 1] || items[items.length - 1]).focus(); }
      else if (e.key === 'Home') { e.preventDefault(); items[0].focus(); }
      else if (e.key === 'End') { e.preventDefault(); items[items.length - 1].focus(); }
      else if (e.key === 'Tab') { closeMenu(false); }
    });
    m.addEventListener('contextmenu', (e) => e.preventDefault());
    menuScrim = h('div', { class: 'cs-scrim', onclick: () => closeMenu(true) });
    document.body.append(menuScrim);
    m.style.visibility = 'hidden';
    document.body.append(m);
    const pad = 8, w = m.offsetWidth, hh = m.offsetHeight;
    m.style.left = Math.max(pad, Math.min(x, window.innerWidth - w - pad)) + 'px';
    m.style.top = Math.max(pad, Math.min(y, window.innerHeight - hh - pad)) + 'px';
    m.style.visibility = '';
    menu = m; menuBack = spec.focusBack || null; menuOpenedAt = Date.now();
    const first = m.querySelector('[role=menuitem]:not([disabled])');
    if (first) first.focus();
    if (phone()) { try { history.pushState({ menu: 1, scan: 1 }, ''); menuPushed = true; } catch (e) { menuPushed = false; } }
  }
  document.addEventListener('pointerdown', (e) => { if (menu && !menu.contains(e.target) && e.target !== menuScrim) closeMenu(false); }, true);
  // A scroll closes it, except the one that focusing the row or the menu itself may cause as it opens.
  window.addEventListener('scroll', (e) => {
    if (!menu || Date.now() - menuOpenedAt < 400 || menu.contains(e.target)) return;
    closeMenu(false);
  }, { capture: true, passive: true });
  window.addEventListener('resize', () => { if (menu) closeMenu(false); });
  window.addEventListener('popstate', () => {
    if (ignorePop) { ignorePop = false; return; }
    if (menu) closeMenu(true, true);
  });
  /* The ways in on a list: the site's (cardmenu.js: right-click, press and hold, the keys); without
     it, the right-click and the keys alone. itemOf(target) gives the row; open(row, x, y). */
  function bindRows(root, itemOf, open) {
    const CM = window.MtgCardMenu;
    if (CM && CM.bind) { CM.bind(root, { itemOf, skip: 'button,input,a', open }); return; }
    root.addEventListener('contextmenu', (e) => { const it = itemOf(e.target); if (!it) return; e.preventDefault(); open(it, e.clientX, e.clientY); });
    root.addEventListener('keydown', (e) => {
      if (!(e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10'))) return;
      const it = itemOf(e.target); if (!it) return;
      e.preventDefault();
      const r = it.getBoundingClientRect();
      open(it, r.left + Math.min(r.width / 2, 40), r.top + Math.min(r.height / 2, 40));
    });
  }
  function kebab(name, onOpen) {
    const b = h('button', { type: 'button', class: 'kebab', 'aria-label': 'Menu for ' + name, title: 'Menu', 'aria-haspopup': 'menu',
      onclick: (e) => { e.stopPropagation(); const r = b.getBoundingClientRect(); onOpen(r.left, r.bottom, b); } }, icon('more'));
    return b;
  }
  /* What was done, in the site's toast when its script is on the page; else as a notice in `box`.
     `actions`: buttons shown after the words (Undo), for 15 s in the toast. */
  function told(box, text, actions) {
    const CM = window.MtgCardMenu;
    if (CM && CM.toast) { CM.toast(text, { ok: true, actions: actions || [], ms: actions && actions.length ? 15000 : undefined }); return; }
    if (box) { box.textContent = ''; box.append(h('div', { class: 'notice ok' }, text, ...(actions || []))); }
  }
  const scryfallLink = (it) => (it.card && it.card.scryfall_uri) || ('https://scryfall.com/search?q=' + encodeURIComponent('!"' + (it.name || '') + '"'));

  /* A box (dialog) on the page: a centred card, a sheet from the bottom on phones. Escape and
     Cancel close it; focus goes into it and back to the opener. body: elements; ok: {label,
     onOk(box) -> promise or value; a thrown error shows in the box} */
  function openBox(title, body, ok, opener) {
    const back = opener || document.activeElement;
    const msg = h('div');
    const box = h('div', { class: 'scan-box', role: 'dialog', 'aria-modal': 'true', 'aria-label': title }, h('h2', { text: title }), ...body, msg);
    const scrim = h('div', { class: 'scan-box-scrim' }, box);
    const close = () => { scrim.remove(); document.removeEventListener('keydown', onKey); if (back && back.isConnected) { try { back.focus(); } catch (e) { /* ignore */ } } };
    const onKey = (e) => { if (e.key === 'Escape') { e.preventDefault(); close(); } };
    const cancel = h('button', { type: 'button', onclick: close }, 'Cancel');
    const go = h('button', { type: 'button', class: 'primary', onclick: async () => {
      go.disabled = true; msg.textContent = '';
      try { await ok.onOk(box); close(); }
      catch (err) { msg.append(h('div', { class: 'notice error', text: why(err) })); go.disabled = false; }
    } }, ok.label);
    box.append(h('div', { class: 'acts' }, cancel, go));
    scrim.addEventListener('click', (e) => { if (e.target === scrim) close(); });
    document.addEventListener('keydown', onKey);
    document.body.append(scrim);
    const first = box.querySelector('input,select,textarea,button');
    if (first) first.focus();
    return box;
  }

  // ------------------------------------------------------------------- list
  function renderList(panel) {
    const name = h('input', { type: 'text', id: 'session-name', placeholder: 'Name this scan (e.g. Trade binder, Aesi upgrades)', value: state.sessionName,
      oninput: (e) => { state.sessionName = e.target.value; state.dirty = true; saveDraft(); } });
    const ul = h('ul', { class: 'items', id: 'items' });
    const summary = h('p', { class: 'muted summary', id: 'summary' });
    const msg = h('div', { id: 'list-msg' });
    const changed = () => { state.dirty = true; saveDraft(); draw(); renderBadge(); };
    // Remove goes at once, with Undo (QOL-01): the row comes back where it was, with its copies
    const remove = (it) => {
      const i = state.items.indexOf(it); if (i < 0) return;
      state.items.splice(i, 1); changed();
      const undo = h('button', { type: 'button', class: 'btn small', onclick: () => {
        undo.disabled = true;
        if (state.items.indexOf(it) >= 0) return;
        state.items.splice(Math.min(i, state.items.length), 0, it); changed();
        told(msg, (it.name || 'The card') + ' is back in the list.');
      } }, 'Undo');
      told(msg, 'Removed ' + (it.name || '?') + '.', [undo]);
    };
    // The card's menu: Open card, Add to deck…, Add to collection, Watch this card (watchlists
    // on), Change printing…, the quantity, Copy name, Open on Scryfall, Remove. Add to deck,
    // Add to collection and Watch are the card menu's own items (cardmenu.js), as on every page.
    const rowMenu = (li, x, y, back) => {
      const it = state.items[Number(li.dataset.index)]; if (!it) return;
      const name = it.name || '?';
      const CM = window.MtgCardMenu;
      const items = [{ text: 'Open card', icon: 'eye', onClick: () => { location.href = '/cards?q=' + encodeURIComponent(name); } },
        { text: 'Add to deck…', icon: 'plus', href: '/cards?q=' + encodeURIComponent(name) }];
      if (CM && CM.collect) items.push({ text: 'Add to binder', icon: 'collection', onClick: () => CM.collect(name) });
      if (CM && CM.watch && document.body.hasAttribute('data-watchlist')) {
        items.push({ text: 'Watch this card', icon: 'bookmark', onClick: () => CM.watch({ name }, { was: false }).catch(() => {}) });
      }
      if (it.card) items.push({ text: 'Printings…', icon: 'image', onClick: () => openPicker(it) });
      items.push({ qty: { get: () => it.quantity, set: (v) => { it.quantity = v; changed(); } } },
        { text: 'Copy name', icon: 'copy', focusBack: true, onClick: async () => {
          try { await navigator.clipboard.writeText(name); told(msg, 'Name copied.'); }
          catch (e) { msg.textContent = ''; msg.append(h('pre', { text: name })); }
        } },
        { text: 'Open on Scryfall', icon: 'external', href: scryfallLink(it), ext: true },
        'sep',
        { text: 'Remove', icon: 'x', danger: true, onClick: () => remove(it) });
      // the row is redrawn after a quantity step, so its ⋮ is looked up when the menu closes
      const backTo = () => { const i = state.items.indexOf(it); return i < 0 ? null : ul.querySelector('li[data-index="' + i + '"] .kebab'); };
      openMenu({ name, label: 'Card: ' + name, items, focusBack: back || backTo }, x, y);
    };
    bindRows(ul, (t) => (t && t.closest ? t.closest('ul.items > li[data-index]') : null), (li, x, y) => rowMenu(li, x, y, null));
    const draw = () => {
      ul.textContent = '';
      state.items.forEach((it, idx) => {
        const card = it.card || {};
        const li = h('li', { 'data-index': String(idx), 'data-name': it.name || '' },
          card.image_small ? h('img', { src: card.image_small, alt: '' }) : h('span', { class: 'thumb' }),
          h('div', { class: 'name' }, h('span', { text: it.name || '?' }),
            h('small', null, h('span', { class: 'status-' + it.status, text: statusLabel(it) }),
              card.set ? h('button', { type: 'button', class: 'setbtn', 'aria-label': 'Printings of ' + (it.name || 'card') + ', now ' + card.set.toUpperCase() + ' ' + card.collector_number,
                onclick: () => openPicker(it) },
                h('span', { class: 'setcode', text: card.set.toUpperCase() + ' ' + card.collector_number }), icon('chev')) : '',
              it.foil ? h('span', { class: 'foil', text: 'Foil' }) : '')),
          h('div', { class: 'stepper', role: 'group', 'aria-label': 'Quantity' },
            h('button', { type: 'button', class: 'minus', 'aria-label': 'fewer', onclick: () => { it.quantity -= 1; if (it.quantity <= 0) state.items.splice(idx, 1); changed(); } }, '−'),
            h('input', { type: 'number', min: '1', max: '999', value: String(it.quantity), 'aria-label': 'Quantity of ' + (it.name || 'card'),
              onchange: (e) => { const v = parseInt(e.target.value, 10); it.quantity = Math.max(1, Math.min(999, v || 1)); changed(); } }),
            h('button', { type: 'button', class: 'plus', 'aria-label': 'more', onclick: () => { it.quantity = Math.min(999, it.quantity + 1); changed(); } }, '+')),
          kebab(it.name || 'card', (x, y, b) => rowMenu(li, x, y, b)));
        ul.append(li);
      });
      const unresolved = state.items.filter((it) => !it.card).length;
      // The saved scan is named, never numbered, here.
      const saved = state.sessionId ? ' · saved' + (state.sessionName ? ' as ' + state.sessionName : '') + (state.dirty ? ' (unsaved changes)' : '') : ' · not saved yet';
      const worth = valueText();
      summary.textContent = state.items.length ? totalCards() + ' cards, ' + state.items.length + ' distinct' + (unresolved ? ', ' + unresolved + ' unresolved' : '') + (worth ? ' · ' + worth : '') + saved : 'Nothing scanned yet.';
    };
    draw();
    const save = h('button', { id: 'save-btn', class: 'primary', onclick: async () => {
      msg.textContent = '';
      if (!state.items.length) { msg.append(h('div', { class: 'notice error', text: 'Scan or type at least one card first.' })); return; }
      try {
        const payload = { name: state.sessionName, items: state.items };
        const out = state.sessionId ? await api('/scan/api/sessions/' + encodeURIComponent(state.sessionId), 'PUT', payload)
          : await api('/scan/api/sessions', 'POST', payload);
        state.sessionId = out.id; state.sessionName = out.name; state.dirty = false; saveDraft(); draw();
        name.value = out.name;
        msg.append(h('div', { class: 'notice ok' }, 'Saved as ', h('strong', { text: out.name }), '. ',
          'In Claude or ChatGPT, say: “get my scan session ', h('em', { text: out.name }), '” to use these cards.'));
        buzz(30);
      } catch (err) { msg.append(h('div', { class: 'notice error', text: 'Save failed: ' + why(err) })); }
    } }, 'Save scan');
    save.classList.add('primary');
    save.title = 'Keep this list on the gateway; your assistant can pick it up with “get my scan session”.';
    const copy = h('button', { class: 'secondary', onclick: async () => {
      const text = state.items.map((it) => it.quantity + ' ' + (it.name || '?') + (it.card && it.card.set ? ' (' + it.card.set.toUpperCase() + ') ' + it.card.collector_number : '')).join('\n');
      try { await navigator.clipboard.writeText(text); msg.textContent = ''; msg.append(h('div', { class: 'notice ok', text: 'Decklist copied.' })); }
      catch (e) { msg.textContent = ''; msg.append(h('pre', { text: text })); }
    } }, 'Copy decklist');
    // A red outline: it only clears the local list (the confirm bar's Yes is the final, solid red step).
    const clear = h('button', { class: 'btn-outline-danger', onclick: () => {
      if (!state.items.length && !state.sessionId) return;
      askConfirm(actions, 'Start a new, empty scan? The saved session (if any) stays on the gateway.', () => {
        state.items = []; state.sessionId = null; state.sessionName = ''; state.dirty = false; saveDraft(); name.value = ''; draw(); renderBadge(); msg.textContent = '';
      });
    } }, 'New scan');
    const actions = h('div', { class: 'list-actions' }, save, copy, clear);
    const tools = h('div', { class: 'list-tools' }, summary, sizeSwitch());
    panel.append(h('div', { class: 'card' }, h('label', { for: 'session-name', text: 'Scan name' }), name, tools, ul, actions), msg);
    if (state.items.length) panel.append(whatNext(msg));
  }

  // "What next": the three places scanned cards can go. Each needs the scan saved first (the deck
  // pages read it by id), so an unsaved list is saved on the way.
  async function ensureSaved() {
    if (state.sessionId && !state.dirty) return state.sessionId;
    const payload = { name: state.sessionName, items: state.items };
    const out = state.sessionId ? await api('/scan/api/sessions/' + encodeURIComponent(state.sessionId), 'PUT', payload)
      : await api('/scan/api/sessions', 'POST', payload);
    state.sessionId = out.id; state.sessionName = out.name; state.dirty = false; saveDraft();
    return out.id;
  }
  function whatNext(msg) {
    const resolved = state.items.filter((it) => it.card);
    const note = (kind, text) => { msg.textContent = ''; msg.append(h('div', { class: 'notice ' + kind, text: text })); };
    const toCollection = h('button', { class: 'secondary', onclick: async () => {
      if (!resolved.length) { note('error', 'No card is matched yet; fix the unresolved ones first.'); return; }
      toCollection.disabled = true;
      try {
        note('', 'Saving ' + plural(resolved.length, 'card') + ' to your binder…');
        const out = await api('/collection/api/add', 'POST', { items: resolved.map((it) => ({ card: it.card, quantity: it.quantity, foil: isFoil(it) })), source: 'scan', scan_session: state.sessionId || undefined });
        const added = out.added || [];
        const n = added.reduce((a, r) => a + (r.added_quantity != null ? r.added_quantity : (r.quantity || 0)), 0);
        msg.textContent = '';
        // Undo takes the copies out again: a new entry is removed, an existing one loses what
        // this save added (final audit, Scan: undo where something changes)
        // Each row leaves `rows` as its undo lands, so when one fails the next press redoes only
        // the rows still in the binder (audit N6: a retry took a reduced row's copies twice and
        // asked for a removed row again), and Undo stays on the page for that press.
        const rows = added.filter((r) => r && r.id != null);
        const copiesOf = (r) => r.added_quantity != null ? r.added_quantity : (r.quantity || 0);
        let taken = 0;  // the copies taken out so far, over every press of Undo
        const undo = rows.length ? h('button', { type: 'button', class: 'btn small', onclick: async () => {
          undo.disabled = true;
          try {
            while (rows.length) {
              const r = rows[0];
              const q = r.name ? '?name=' + encodeURIComponent(r.name) : '';
              if (r.went_to === 'new') await api('/collection/api/rows/' + encodeURIComponent(r.id) + q, 'DELETE');
              else await api('/collection/api/rows/' + encodeURIComponent(r.id), 'POST', { delta: -(r.added_quantity || 0), name: r.name || undefined });
              taken += copiesOf(r);
              rows.shift();
            }
            note('ok', 'Taken out of your binder again.');
          } catch (err) {
            // a partial undo says what came out and that Undo takes out the rest (audit N13)
            undo.disabled = false;
            msg.textContent = '';
            const said = taken ? 'Took ' + taken + ' of ' + n + ' copies out of your binder; the rest could not be taken out: ' + why(err) + ' Press Undo again for the rest. '
              : 'Could not undo: ' + why(err) + ' ';
            msg.append(h('div', { class: 'notice error' }, said, undo));
          }
        } }, 'Undo') : null;
        msg.append(h('div', { class: 'notice ok' }, 'Saved ' + plural(added.length, 'card') + ' (' + n + ' copies) to your binder. ', h('a', { href: '/collection' }, 'Open the binder'),
          (out.skipped || []).length || resolved.length < state.items.length ? ' Cards Archidekt could not match were left out.' : '', ...(undo ? [' ', undo] : [])));
        if (state.sessionId) { state.sessionId = null; state.sessionName = ''; state.dirty = false; saveDraft(); renderBadge(); }
        buzz(30);
      } catch (err) { note('error', 'Could not add to the binder: ' + why(err)); }
      toCollection.disabled = false;
    } }, 'Save to binder');
    const deckSel = h('select', { id: 'deck-pick', 'aria-label': 'Deck to add the cards to' }, h('option', { value: '', text: 'Loading your decks…' }));
    const toDeck = h('button', { class: 'secondary', disabled: true, onclick: async () => {
      if (!deckSel.value) { note('error', 'Pick a deck first.'); return; }
      try { const id = await ensureSaved(); location.href = '/decks/' + encodeURIComponent(deckSel.value) + '?scan_session=' + encodeURIComponent(id); }
      catch (err) { note('error', 'Could not save the scan: ' + why(err)); }
    } }, 'Add to deck');
    api('/api/v1/decks').then((out) => {
      deckSel.textContent = '';
      const decks = (out.decks || []).slice().sort((a, b) => String(a.name).localeCompare(String(b.name)));
      if (!decks.length) { deckSel.append(h('option', { value: '', text: 'No decks on your Archidekt account yet' })); return; }
      deckSel.append(h('option', { value: '', text: 'Choose a deck…' }));
      decks.forEach((d) => deckSel.append(h('option', { value: String(d.id), text: d.name })));
      toDeck.disabled = false;
    }).catch((err) => { deckSel.textContent = ''; deckSel.append(h('option', { value: '', text: /link/i.test(String(err.message)) ? 'Link Archidekt on the Account page first' : 'Decks unavailable: ' + why(err) })); });
    const newDeck = h('button', { class: 'secondary', onclick: async () => {
      try { const id = await ensureSaved(); location.href = '/decks/new?scan_session=' + encodeURIComponent(id); }
      catch (err) { note('error', 'Could not save the scan: ' + why(err)); }
    } }, 'New deck from these cards');
    return h('section', { class: 'card next', 'aria-label': 'What next' },
      h('h2', { text: 'What next?' }),
      h('div', { class: 'nextrow' }, h('div', { class: 'what' }, h('strong', { text: 'Keep them as owned cards' }), h('small', { class: 'muted', text: 'Adds the matched cards to your binder; the scan is then done with.' })), toCollection),
      h('div', { class: 'nextrow' }, h('div', { class: 'what' }, h('strong', { text: 'Add them to one of your decks' }), h('small', { class: 'muted', text: 'Opens the deck with these cards ready to review: pick their categories, then add them.' }), deckSel), toDeck),
      h('div', { class: 'nextrow' }, h('div', { class: 'what' }, h('strong', { text: 'Start a new deck' }), h('small', { class: 'muted', text: 'Opens the new-deck form with this list as the decklist.' })), newDeck));
  }

  // --------------------------------------------------------------- sessions
  async function renderSessions(panel) {
    panel.append(h('p', { class: 'muted', text: 'Loading…' }));
    try {
      const out = await api('/scan/api/sessions');
      if (state.tab !== 'sessions') return; // another tab took the panel while the list loaded
      panel.textContent = '';
      if (!out.sessions.length) { panel.append(h('div', { class: 'card', text: 'No saved scans yet.' })); return; }
      const ul = h('ul', { class: 'sessions items' });
      const byId = {};
      const open = async (s) => { const full = await api('/scan/api/sessions/' + encodeURIComponent(s.id)); state.items = full.items; state.sessionId = full.id; state.sessionName = full.name; state.dirty = false; saveDraft(); renderBadge(); showTab('list'); };
      // Delete keeps its yes/no bar, next to the row's own delete button.
      const del = (s, anchor) => askConfirm(anchor, 'Delete “' + s.name + '” from the gateway?', async () => {
        await api('/scan/api/sessions/' + encodeURIComponent(s.id), 'DELETE', {});
        if (state.sessionId === s.id) { state.sessionId = null; state.dirty = true; saveDraft(); }
        showTab('sessions');
      });
      const rename = (s, opener) => {
        const input = h('input', { type: 'text', id: 'rename-input', maxlength: '200', value: s.name, 'aria-label': 'New name' });
        openBox('Rename scan', [h('div', null, h('label', { for: 'rename-input', text: 'New name' }), input)], { label: 'Rename', onOk: async () => {
          const name = input.value.trim(); if (!name) throw new Error('Give the scan a name.');
          const out = await api('/scan/api/sessions/' + encodeURIComponent(s.id), 'PUT', { name });
          if (state.sessionId === s.id) { state.sessionName = out.name; saveDraft(); }
          showTab('sessions');
        } }, opener);
      };
      // The row's menu: Open, Rename…, Delete….
      const rowMenu = (li, x, y, back) => {
        const s = byId[li.dataset.id]; if (!s) return;
        const delBtn = li.querySelector('.btn-outline-danger');
        openMenu({ name: s.name, label: 'Scan: ' + s.name, items: [
          { text: 'Open', icon: 'eye', onClick: () => open(s) },
          { text: 'Rename…', icon: 'edit', onClick: () => rename(s, back || li.querySelector('.kebab')) },
          'sep',
          { text: 'Delete…', icon: 'trash', danger: true, onClick: () => del(s, delBtn) },
        ], focusBack: back || li.querySelector('.kebab') }, x, y);
      };
      bindRows(ul, (t) => (t && t.closest ? t.closest('ul.sessions > li[data-id]') : null), (li, x, y) => rowMenu(li, x, y, null));
      out.sessions.forEach((s) => {
        byId[s.id] = s;
        const li = h('li', { 'data-id': s.id },
          h('a', { href: '#', onclick: (e) => { e.preventDefault(); open(s); } },
            h('strong', { text: s.name, title: s.name }), h('small', { style: 'display:block', class: 'muted', text: text.plural(s.card_count, 'card') + ' · ' + s.status + (s.unresolved ? ' · ' + s.unresolved + ' unresolved' : '') + ' · ' + text.when(s.updated_at * 1000) })),
          h('button', { class: 'btn-outline-danger', 'aria-label': 'Delete ' + s.name, title: 'Delete', onclick: (e) => del(s, e.currentTarget) }, icon('trash')),
          kebab(s.name, (x, y, b) => rowMenu(li, x, y, b)));
        ul.append(li);
      });
      panel.append(h('div', { class: 'card' }, ul));
      const asked = ASK_DELETE && byId[ASK_DELETE] && ul.querySelector('li[data-id="' + CSS.escape(ASK_DELETE) + '"] .btn-outline-danger');
      if (asked && !state.askedDelete) { state.askedDelete = true; del(byId[ASK_DELETE], asked); }
    } catch (err) {
      if (state.tab !== 'sessions') return;
      panel.textContent = ''; panel.append(h('div', { class: 'notice error', text: 'Could not load sessions: ' + why(err) }));
    }
  }

  // ---------------------------------------------------------------- install
  function install() {
    if (state.installPrompt) { state.installPrompt.prompt(); state.installPrompt = null; const b = $('#install-btn'); if (b) b.classList.remove('show'); }
  }
  window.addEventListener('beforeinstallprompt', (e) => { e.preventDefault(); state.installPrompt = e; const b = $('#install-btn'); if (b) b.classList.add('show'); });
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/scan/sw.js?v=' + encodeURIComponent(cfg.version), { scope: '/scan' }).catch(() => {});
  window.addEventListener('pagehide', stopCamera);
  document.addEventListener('visibilitychange', () => { if (document.hidden) stopCamera(); else if (state.tab === 'camera') { const v = root.querySelector('video'); if (v && !state.stream) startCamera(v); } });

  // Test and debugging hooks (read-only view of state plus the pure helpers).
  window.__scan = { state, cleanOcr, preprocess, addItem, scanRegion, showTab, api,
    parseInfoLine, cardRequest, infoRegionOf, setSetLock, getSetLock, setFoilDefault, getFoilDefault,
    flattenCard, flatTitleRegion, flatInfoRegion, glareOf, torchSupported, setTorch, getTorch, cameraRanges, setCamera,
    tierOf, handleContinuous, undoLastAdd, startContinuous, stopContinuous, noCardFrame, noOutlineFrame, nameIsComplete, ensureOcr,
    scanFile, guideTitleRegion, listValue, sharpnessOf, photoCanvas,
    loadPrints, choosePrinting, setFoil, foilChoices, openPicker, closePicker,
    // picture scanning (0.7.47); ownCamera tells the Android app this page is the scanner itself,
    // which it is once the picture index is ready (until then the app's own camera panel scans)
    ownCamera: PICTURES, identifyPicture, pictureResult, pickPrinting, watchFrame, clampArea, editArea, showMiss, addPicture, changeAdded, undoAdded, openSettings, closeSettings };

  loadDraft();
  loadDeviceChoices();
  render();
})();
