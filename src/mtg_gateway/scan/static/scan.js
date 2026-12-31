(function () {
  'use strict';

  const cfg = JSON.parse(document.getElementById('scan-config').textContent);
  const root = document.getElementById('scan-app');
  const DRAFT_KEY = 'mtg-scan-draft-v1:' + (cfg.draft || 'anon');
  const OCR_WHITELIST = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 ,'-/.";
  const INFO_WHITELIST = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/•★ ";
  const LANGS = ['EN', 'DE', 'FR', 'IT', 'ES', 'PT', 'JA', 'KO', 'RU', 'ZHS', 'ZHT', 'PH'];
  const LIST_KEY = 'mtg-scan-list-v1:' + (cfg.draft || 'anon') + ':';
  const BINDER_KEY = 'mtg-scan-binder-v1:' + (cfg.draft || 'anon');
  const OPTIONS_KEY = 'mtg-scan-options-v1:' + (cfg.draft || 'anon');
  const TAB_KEY = 'mtg-scan-tab:' + (cfg.draft || 'anon');
  const MAX_COPIES = 999;
  const LINE_ENDS = /\r\n|[^\t -~\u00a0-\u2027\u202a-\uffff]/;
  const T = Object.assign({ auto_add_confidence: 80, foil_star_ink_ratio: 0.09, glare_ratio: 0.08, min_ocr_confidence: 50 },
    cfg.thresholds || {});
  const G = window.ScanGeometry || null;
  const PHOTO_MAX = 2400;
  const GUIDE_WIDTH = 0.4;
  const SHARP_MIN = 40;

  const PICTURES = !!cfg.pictures;
  const SAT_KEY = 'mtg-scan-saturation';
  const AREA_KEY = 'mtg-scan-area';
  const WATCH_GAP_MS = 250;
  const STEADY_SHIFT = 0.03;
  const SAT_MIN = 0.5, SAT_MAX = 2;
  const UNSURE_LOOKS = 4;
  const SEND_W = 488, SEND_H = 680;
  const AREA_DEFAULT = { x: 0.5, y: 0.5, w: GUIDE_WIDTH };

  const ASK_DELETE = new URL(location.href).searchParams.get('delete');
  const state = {
    items: [],
    setLock: '',
    foilDefault: false,
    sessionId: null,
    newId: null,
    rev: null,
    sends: [],
    sessionName: '',
    paste: '',
    resolving: 0,
    dirty: false,
    scan: {},
    tab: ASK_DELETE ? 'sessions' : 'camera',
    stream: null,
    torch: false,
    continuous: false,
    scanning: false,
    autoAdded: [],
    unidentified: [],
    lastPicture: null,
    lastAutoKey: null,
    rejectedKey: null,
    noCardFrames: 0,
    lastGuideKey: null,
    lastRead: null,
    stats: { frames: 0, lookups: 0, reused: 0, skipped: 0 },
    ocr: null,
    ocrState: cfg.ocr ? 'idle' : 'missing',
    pending: null,
    saturation: 1,
    lastAdded: null,
    watching: false,
    identifying: false,
    steady: { corners: null, n: 0 },
    holdUntilGone: false,
    guesses: [],
    miss: null,
    noCamera: '',
    area: Object.assign({}, AREA_DEFAULT),
    installPrompt: null,
  };

  const why = (err) => {
    const said = (err instanceof TypeError || !navigator.onLine)
      ? 'no connection to the gateway. Check your connection and try again'
      : (err && err.message) || String(err);
    return /[.!?…]$/.test(said) ? said : said + '.';
  };
  const text = {
    plural: (n, w) => (window.MtgText ? window.MtgText.plural(n, w) : n + ' ' + (Number(n) === 1 ? w : w + 's')),
    when: (v) => (window.MtgText ? window.MtgText.when(v) : new Date(v).toLocaleString())
  };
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
  const $ = (sel) => root.querySelector(sel) || document.querySelector('.mtgbox ' + sel);
  const plural = (n, word) => text.plural(n, word);
  const buzz = (ms) => { try { if (navigator.vibrate) navigator.vibrate(ms); } catch (e) {  } };

  const RESOLVE_PATH = '/scan/api/resolve';
  const BUSY_RETRY_MS = [400, 900, 1600];
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  let resolveQueue = Promise.resolve();

  function api(path, method, body, sent) {
    if (path !== RESOLVE_PATH) return request(path, method, body, [], sent);
    const run = resolveQueue.then(() => request(path, method, body, BUSY_RETRY_MS));
    resolveQueue = run.catch(() => {});
    return run;
  }

  async function request(path, method, body, busyRetries, sent) {
    const opts = { method: method || 'GET', credentials: 'same-origin', headers: {} };
    if (opts.method !== 'GET') opts.headers['X-CSRF-Token'] = cfg.csrf;
    if (sent) opts.headers['X-Save-Id'] = sent.number;
    if (sent && sent.again) opts.headers['X-Save-Sent-Ago'] = String(Math.max(0, Date.now() - sent.at));
    if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    let resp = null, data = null, lost = false;
    try { resp = await fetch(path, opts); } catch (e) {
      if (e && opts.method !== 'GET') e.lost = true;
      throw e;
    }
    try { data = await resp.json(); } catch (e) { lost = opts.method !== 'GET'; data = { ok: false, error: 'bad_response' }; }
    if (resp.status === 401) {
      location.href = (data && data.login) || '/login?next=/scan';
      throw new Error('signed out');
    }
    if (resp.status === 429 && data && data.error === 'busy' && busyRetries.length) {
      await sleep(busyRetries[0]);
      return request(path, method, body, busyRetries.slice(1), sent);
    }
    if (!resp.ok || !data.ok) throw Object.assign(new Error((data && data.message) || (data && data.error) || ('HTTP ' + resp.status)), { unsure: !!data && data.error === 'accepted', kind: data && data.error, lost, answered: !!resp.headers.get('X-MTG-Answered'),
      refusedBefore: resp.headers.get('X-MTG-Answered') === 'again' && !!data && data.ok === false && !['accepted', 'server_error'].includes(data.error) && !data.may_have_changed && !(data.added || []).length, added: (data && data.added) || [] });
    return data;
  }

  async function sendNumbered(path, method, body, sent) {
    try { return await api(path, method, body, sent); }
    catch (err) {
      if (!sent.again || !err || !err.refusedBefore) throw err;
      Object.assign(sent, { number: window.MtgFetch.saveId(), at: Date.now(), again: false });
      saveDraft();
      return api(path, method, body, sent);
    }
  }

  const randomId = () => Array.from(crypto.getRandomValues(new Uint8Array(9)), (b) => (b + 256).toString(16).slice(1)).join('');
  const locks = navigator.locks;
  const draftKey = (id) => LIST_KEY + id;
  const unsaved = (d) => !!d.dirty && d.items.length > 0;
  let tabId = null, spare = '', dropSpare = () => {}, wrote = false, stored = true, letGo = () => {}, given = Promise.resolve(), kept = null;
  function readDraft(key) {
    try { const d = JSON.parse(localStorage.getItem(key) || 'null'); return d && Array.isArray(d.items) ? d : null; }
    catch (e) { return null; }
  }
  const binderSent = new WeakMap();
  function binderSaves() {
    try { const d = JSON.parse(localStorage.getItem(BINDER_KEY) || 'null'); return d && typeof d === 'object' ? d : {}; }
    catch (e) { return {}; }
  }
  function keepBinderSaves(change) {
    try {
      const all = binderSaves(); change(all);
      const left = Object.entries(all).sort((a, b) => b[1].at - a[1].at).slice(0, 50);
      if (left.length) localStorage.setItem(BINDER_KEY, JSON.stringify(Object.fromEntries(left)));
      else localStorage.removeItem(BINDER_KEY);
    } catch (e) {  }
  }
  function sentToBinder() { return binderSent.get(state.scan) || (state.sessionId && binderSaves()[state.sessionId]) || null; }
  function endBinderSave(scan, sent) {
    binderSent.delete(scan);
    const now = binderSent.get(state.scan);
    if (now && now.number === sent.number) binderSent.delete(state.scan);
    keepBinderSaves((all) => { Object.keys(all).forEach((id) => { if (all[id].number === sent.number) delete all[id]; }); });
    saveDraft();
  }
  function newScan() {
    const sent = binderSent.get(state.scan);
    state.scan = {};
    if (sent) binderSent.set(state.scan, sent);
  }
  const inBinder = (it) => (it.in_binder && it.in_binder.of === lineKey(it) ? it.in_binder.n : 0);
  function markInBinder(it, copies) {
    const n = inBinder(it) + copies;
    if (n > 0) it.in_binder = { of: lineKey(it), n }; else delete it.in_binder;
  }
  const joined = new WeakMap(), onWay = new WeakMap();
  const rowNow = (it) => { let row = it; while (joined.has(row)) row = joined.get(row); return row; };
  function capMarks(it) {
    const way = onWay.get(it), sent = way && way.key === lineKey(it) ? way.n : 0;
    let over = inBinder(it) + sent - it.quantity;
    if (over <= 0) return;
    const less = Math.min(over, sent);
    if (less) { way.n -= less; over -= less; }
    if (over > 0) markInBinder(it, -over);
  }
  function shareMarks(items, begun, undone) {
    const have = {};
    let changed = false;
    new Set(begun.rows.concat(begun.items)).forEach((it) => { if (it.in_binder && !joined.has(it)) have[it.in_binder.of] = (have[it.in_binder.of] || 0) + it.in_binder.n; });
    items.forEach((it) => {
      const key = lineKey(it), was = inBinder(it), n = Math.min(it.quantity, have[key] || 0);
      if (n) have[key] -= n;
      if ((n > was || undone && n < was) && begun.keys.includes(key)) { changed = true; markInBinder(it, n - was); }
    });
    return changed;
  }
  function markSent(it, key, copies) {
    const row = rowNow(it);
    if (lineKey(row) === key) markInBinder(row, copies);
    else if (row.in_binder && row.in_binder.of === key) { row.in_binder.n += copies; if (row.in_binder.n <= 0) delete row.in_binder; }
    else if (copies > 0 && !inBinder(row)) row.in_binder = { of: key, n: copies };
  }
  const PAGE_ONLY = ['prices', 'in_binder'];
  const itemsText = (items) => JSON.stringify(items, (k, v) => (PAGE_ONLY.includes(k) ? undefined : v));
  function listMark(items) {
    const said = JSON.stringify(items.map((it) => [it.card.name, it.card.scryfall_id || it.card.id || [it.card.set, it.card.collector_number], it.quantity, it.finish]));
    let a = 5381, b = 52711;
    for (let i = 0; i < said.length; i += 1) { a = Math.imul(a, 33) ^ said.charCodeAt(i); b = Math.imul(b, 31) ^ said.charCodeAt(i); }
    return items.length + '.' + (a >>> 0).toString(36) + '.' + (b >>> 0).toString(36);
  }
  function saveOptions() {
    try { localStorage.setItem(OPTIONS_KEY, JSON.stringify({ setLock: state.setLock, foilDefault: state.foilDefault })); } catch (e) {  }
  }
  function noteUnkept() {
    const old = $('#not-kept'), show = !stored && unsaved(state) && !!window.__scan;
    if (show === !!old) return;
    if (old) old.remove();
    else root.prepend(h('div', { class: 'notice warn', id: 'not-kept', role: 'status', text: 'This browser can’t keep this list: its storage is full or switched off. The list is gone when you close the page, so press Save scan in the List tab.' }));
    fitCamera(false);
  }
  function saveDraft() {
    if (!state.items.length) binderSent.delete(state.scan);
    const done = storeDraft();
    if (tabId) { stored = done; noteUnkept(); }
    return done;
  }
  function storeDraft() {
    if (!tabId) return false;
    if (takenOver()) return leaveToOtherTab(true) && stored;
    const key = draftKey(spare || tabId), sent = binderSent.get(state.scan);
    wrote = true;
    if (sent && state.sessionId) keepBinderSaves((all) => { all[state.sessionId] = sent; });
    try {
      const value = state.items.length || state.sessionId || state.sessionName
        ? JSON.stringify({ items: state.items, sessionId: state.sessionId, newId: state.newId, rev: state.rev, sends: state.sends, sessionName: state.sessionName, dirty: state.dirty, binder: sent, at: Date.now() }) : null;
      if (value) localStorage.setItem(key, value); else localStorage.removeItem(key);
      if (!spare) kept = value;
      return true;
    } catch (e) { return false; }
  }
  function holdLock(name) {
    let done = false, free = () => {};
    locks.request(name, () => (done ? null : new Promise((end) => { free = end; }))).catch(() => {});
    return () => { done = true; free(); };
  }
  function takeTab(id, fresh) {
    const before = given;
    letGo(); dropSpare(); dropSpare = () => {};
    tabId = id; wrote = false; spare = fresh || !locks ? '' : randomId();
    try { kept = localStorage.getItem(draftKey(id)); sessionStorage.setItem(TAB_KEY, id); } catch (e) {  }
    if (!locks) return before;
    if (spare) dropSpare = holdLock(draftKey(spare));
    let ended = false, free = () => {};
    const asked = new AbortController(), late = setTimeout(() => asked.abort(), 2000);
    letGo = () => { ended = true; clearTimeout(late); asked.abort(); free(); };
    given = locks.request(draftKey(id), { signal: asked.signal }, () => {
      clearTimeout(late);
      if (ended || !keepTab()) return null;
      return new Promise((done) => { free = done; });
    }).catch(() => { if (ended) return; if (asked.signal.aborted) leaveToOtherTab(); else keepTab(); });
    return before;
  }
  function takenOver(now) {
    if (locks || !tabId) return false;
    try { return (now === undefined ? localStorage.getItem(draftKey(tabId)) : now) !== kept; } catch (e) { return false; }
  }
  function keepTab() {
    if (!spare) return true;
    let now = kept;
    try { now = localStorage.getItem(draftKey(tabId)); } catch (e) {  }
    if (now !== kept && wrote) { leaveToOtherTab().then(offerOtherLists); return false; }
    const was = spare; spare = ''; dropSpare();
    if (now === null && kept !== null) saveDraft();
    else if (now !== kept) {
      kept = now; fillList(readDraft(draftKey(tabId)));
      redraw();
    } else if (wrote && saveDraft()) try { localStorage.removeItem(draftKey(was)); } catch (e) {  }
    return true;
  }
  function redraw() {
    if (window.__scan) { renderBadge(); if (state.tab === 'list') showTab('list'); }
  }
  function leaveToOtherTab(copy) {
    const theirs = copy || wrote ? null : readDraft(draftKey(tabId)), had = state.items.length > 0;
    if (theirs) fillList(null);
    state.newId = null;
    const before = takeTab(spare || randomId(), true);
    if (!theirs) {
      saveDraft();
      if (had) Menu.toast('This list is open in another tab too. This tab goes on with a copy of it.');
      return before;
    }
    redraw();
    if (!had) return before;
    const mine = sameList(), take = h('button', { type: 'button', class: 'btn small', onclick: () => {
      take.disabled = true;
      if (!mine() || state.items.length) { Menu.toast('This tab has a list of its own now, so nothing was copied.', { error: true }); return; }
      fillList(Object.assign(theirs, { newId: null })); saveDraft(); redraw();
      Menu.toast('This tab has its own copy now. If you save both lists to your binder, their cards are added twice.');
    } }, 'Copy it here');
    told('This list is open in another tab, so this tab starts an empty one.', [take]);
    return before;
  }
  function keptDrafts() {
    const out = [];
    try {
      Object.keys(localStorage).filter((k) => k === DRAFT_KEY || k.startsWith(LIST_KEY)).forEach((key) => { const d = readDraft(key); if (d) out.push(Object.assign(d, { key })); });
    } catch (e) {  }
    return out.sort((a, b) => (b.at || 0) - (a.at || 0));
  }
  async function openElsewhere() {
    if (!locks) return null;
    try { const q = await locks.query(); return new Set(q.held.concat(q.pending).map((l) => l.name)); } catch (e) { return null; }
  }
  function fillList(d) {
    state.scan = {};
    if (d && d.binder && d.binder.number) binderSent.set(state.scan, d.binder);
    state.items = (d && d.items) || []; state.sessionId = (d && d.sessionId) || null; state.newId = (d && d.newId) || null; state.rev = (d && d.rev) || null; state.sends = (d && d.sends) || [];
    state.sessionName = (d && d.sessionName) || ''; state.dirty = !!(d && d.dirty);
    state.autoAdded = []; state.lastAdded = null;
  }
  function moveDraftHere(d) {
    fillList(d);
    if (d.key !== DRAFT_KEY) return takeTab(d.key.slice(LIST_KEY.length));
    const before = takeTab(randomId(), true);
    try {
      const old = localStorage.getItem(DRAFT_KEY);
      localStorage.removeItem(DRAFT_KEY);
      if (!saveDraft()) localStorage.setItem(DRAFT_KEY, old);
    } catch (e) {  }
    return before;
  }
  function loadDraft() {
    let own = null;
    try {
      const chosen = JSON.parse(localStorage.getItem(OPTIONS_KEY) || localStorage.getItem(DRAFT_KEY) || 'null') || {};
      if (typeof chosen.setLock === 'string') state.setLock = chosen.setLock;
      if (typeof chosen.foilDefault === 'boolean') state.foilDefault = chosen.foilDefault;
      saveOptions();
      own = sessionStorage.getItem(TAB_KEY);
    } catch (e) {  }
    if (own) { takeTab(own); fillList(readDraft(draftKey(own))); return null; }
    takeTab(randomId(), true);
    return keptDrafts().length ? openElsewhere().then((open) => {
      const last = open && keptDrafts().find((d) => !open.has(d.key));
      if (last) moveDraftHere(last);
    }) : null;
  }
  async function offerOtherLists() {
    const open = await openElsewhere(), mine = [draftKey(tabId), draftKey(spare)];
    const others = keptDrafts().filter((d) => !mine.includes(d.key) && !(open && open.has(d.key)));
    if (open) others.filter((d) => !unsaved(d)).forEach((d) => { try { localStorage.removeItem(d.key); } catch (e) {  } });
    const old = $('#other-lists'); if (old) old.remove();
    const rows = others.filter(unsaved); if (!rows.length) { fitCamera(false); return; }
    const free = async (d) => {
      const held = await openElsewhere();
      if (!held || !held.has(d.key)) return true;
      Menu.toast('That list is open in another tab now.', { error: true }); offerOtherLists();
      return false;
    };
    const copiesOf = (d) => d.items.reduce((n, it) => n + it.quantity, 0), cards = (d) => plural(copiesOf(d), 'card');
    root.prepend(h('div', { id: 'other-lists', role: 'status' }, ...rows.map((d) => {
      const drop = h('button', { type: 'button', class: 'btn small', onclick: () => askConfirm(drop, 'Delete this list?', 'Its ' + cards(d) + (copiesOf(d) === 1 ? ' is' : ' are') + ' not saved anywhere else. There is no undo.', 'Delete', async () => {
        if (!await free(d)) return;
        try { localStorage.removeItem(d.key); } catch (e) {  }
        offerOtherLists();
      }) }, 'Delete it');
      return h('div', { class: 'notice warn draft-note' }, h('span', null, 'Another list that is not saved is kept in this browser: ' + (d.sessionName ? '“' + d.sessionName + '”, ' : '') + cards(d) + (d.at ? ', ' + text.when(d.at) : '') + '.'),
        h('div', { class: 'pair' }, h('button', { type: 'button', class: 'btn small', onclick: async () => {
          if (!await free(d)) return;
          const now = readDraft(d.key);
          if (!now) { offerOtherLists(); return; }
          const before = moveDraftHere(Object.assign(now, { key: d.key }));
          renderBadge(); showTab('list');
          before.then(offerOtherLists);
        } }, 'Open it'), drop));
    })));
    fitCamera(false);
  }

  function loadDeviceChoices() {
    try {
      const sat = parseFloat(localStorage.getItem(SAT_KEY));
      if (isFinite(sat)) state.saturation = Math.max(SAT_MIN, Math.min(SAT_MAX, sat));
      const a = JSON.parse(localStorage.getItem(AREA_KEY) || 'null');
      if (a && [a.x, a.y, a.w].every((v) => typeof v === 'number' && isFinite(v))) {
        const part = (v, low, high) => Math.max(low, Math.min(high, v));
        state.area = { x: part(a.x, 0, 1), y: part(a.y, 0, 1), w: part(a.w, 0.25, 0.9) };
      }
    } catch (e) {  }
  }
  function saveDeviceChoices() {
    try { localStorage.setItem(SAT_KEY, String(state.saturation)); localStorage.setItem(AREA_KEY, JSON.stringify(state.area)); }
    catch (e) {  }
  }
  function clampArea(a) {
    const cam = $('#camera'), ratio = cam && cam.clientHeight ? cam.clientWidth / cam.clientHeight : 3 / 4;
    const most = Math.min(0.9, 0.95 * 63 / 88 / ratio);
    const w = Math.max(Math.min(0.25, most), Math.min(most, a.w));
    const hw = w / 2, hh = (w * 88 / 63) * ratio / 2;
    return { w, x: Math.max(hw, Math.min(1 - hw, a.x)), y: Math.max(hh, Math.min(1 - hh, a.y)) };
  }

  function addItem(res, quantity) {
    const qty = Math.max(1, Math.min(MAX_COPIES, quantity || res.quantity || 1));
    const card = res.card || null;
    const foil = typeof res.foil === 'boolean' ? res.foil : undefined;
    const key = card ? card.scryfall_id : null;
    const finish = settleFinish({ card, foil, finish: res.finish }).finish;
    const existing = key && state.items.find((it) => it.card && it.card.scryfall_id === key && finishOf(it) === finishOf({ foil, finish }) && it.quantity + qty <= MAX_COPIES);
    const named = !!card && (res.status === 'printing' || !!(res.input && res.input.set && res.input.set.toLowerCase() === card.set));
    if (existing) {
      capMarks(existing);
      existing.quantity += qty;
      if (named) existing.set_named = true;
    }
    else state.items.push({ quantity: qty, name: card ? card.name : (res.input && res.input.name) || res.name || '',
      status: res.status || (card ? 'exact' : 'not_found'), note: res.note || '', card, foil, finish, printing_not_found: res.printing_not_found || undefined,
      set_named: card ? named : undefined });
    state.dirty = true;
    saveDraft();
    renderBadge();
    afterFrames(3, showListTab);
    return existing || state.items[state.items.length - 1];
  }
  const sameList = () => { const list = state.items; return () => state.items === list; };
  const inList = (it) => state.items.indexOf(it) >= 0;
  const decided = (res) => (res.status === 'conflict' ? Object.assign({}, res, { status: 'exact', note: 'added by hand; the set and number are another card' }) : res);

  const oneName = (name) => { const faces = String(name || '').split(' // '); return faces.length === 2 && faces[0] === faces[1] ? faces[0] : String(name || ''); };
  const totalCards = () => state.items.reduce((n, it) => n + it.quantity, 0);
  const isFoil = (x) => !!(x && x.foil === true);
  const finishOf = (x) => (x && x.finish === 'etched' ? 'etched' : isFoil(x) ? 'foil' : 'nonfoil');
  function settleFinish(x) {
    const made = (x.card && x.card.finishes) || [];
    if (made.length && !made.includes('etched')) x.finish = undefined;
    else if (isFoil(x) && made.length && !made.includes('foil')) x.finish = 'etched';
    return x;
  }
  const lineKey = (x) => (x && x.card ? x.card.scryfall_id + '|' + finishOf(x) : null);

  const INTRO_KEY = 'scan.intro';
  const introPref = () => (window.MtgPrefs ? window.MtgPrefs.get(INTRO_KEY) : undefined);
  const introSeen = () => introPref() === true;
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
      h('a', { href: '#intro', class: 'tlink', id: 'how-it-works', onclick: (e) => { e.preventDefault(); showIntro(); } }, 'How scanning works'), '.'));
    const installBtn = h('button', { class: 'install', id: 'install-btn', onclick: install }, 'Add to home screen');
    root.append(installBtn);
    if (state.installPrompt) installBtn.classList.add('show');
    showTab(state.tab);
  }
  function tabButton(id, label) {
    const b = h('button', { role: 'tab', 'data-tab': id, onclick: () => { const track = videoTrack(); if (id !== 'camera' || state.tab !== id || !track || track.readyState !== 'live') showTab(id, { focus: true }); } }, label);
    if (id === 'list') b.append(' ', h('span', { class: 'badge' + (totalCards() ? ' warn' : ''), id: 'list-badge', text: String(totalCards()) }));
    return b;
  }
  function renderBadge() {
    const b = $('#list-badge');
    if (b) { b.textContent = String(totalCards()); b.classList.toggle('warn', !!totalCards()); }
    drawTally();
    readPrices();
  }

  const afterFrames = (n, run) => { if (n) requestAnimationFrame(() => afterFrames(n - 1, run)); else run(); };
  function showListTab() {
    const b = $('.tabs [data-tab=list]'), row = b && b.parentElement;
    if (!row || row.scrollWidth <= row.clientWidth + 1) return;
    const r = row.getBoundingClientRect(), at = b.getBoundingClientRect();
    row.scrollLeft += at.left - r.left - (r.width - at.width) / 2;
  }

  function renderTally() {
    const b = h('button', { type: 'button', class: 'oncam tally', id: 'scan-tally', hidden: true, onclick: () => showTab('list') });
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
  function valueText() {
    const hook = (window.__scan && window.__scan.listValue) || listValue;
    let value = null;
    try { value = hook(state.items); } catch (e) { value = null; }
    if (!value || typeof value.amount !== 'number' || !isFinite(value.amount)) return '';
    let money = '';
    try { money = new Intl.NumberFormat(undefined, { style: 'currency', currency: value.currency || 'USD' }).format(value.amount); }
    catch (e) { return ''; }
    const left = [value.unpriced ? value.unpriced + ' without a price' : '', value.unread ? value.unread + ' with a price that could not be read' : ''].filter(Boolean).join(', ');
    return money + (left ? ' (' + left + ')' : '');
  }
  function linePrice(it) {
    const prices = it && it.card && it.card.prices;
    if (!prices) return null;
    const v = parseFloat(prices[{ etched: 'usd_etched', foil: 'usd_foil', nonfoil: 'usd' }[finishOf(it)]]);
    return isFinite(v) && v >= 0 ? v : null;
  }
  const PRICES_AGAIN_MS = 60000, PRICES_AT_A_TIME = 250;
  const pricesAsked = new Map();
  let pricesFailed = false;
  const unread = () => state.items.filter((it) => it.card && it.card.scryfall_id && !it.card.prices);
  async function readPrices() {
    const now = Date.now(), asked = new Map();
    unread().map((it) => it.card).filter((c) => !(now - pricesAsked.get(c.scryfall_id) < PRICES_AGAIN_MS))
      .forEach((c) => { pricesAsked.set(c.scryfall_id, now); asked.set(c.scryfall_id, { id: c.scryfall_id, oracle_id: c.oracle_id }); });
    if (!asked.size) return;
    const same = sameList(), all = [...asked.values()];
    let found = {};
    try {
      for (let i = 0; i < all.length; i += PRICES_AT_A_TIME) Object.assign(found, (await api('/scan/api/prices', 'POST', { cards: all.slice(i, i + PRICES_AT_A_TIME) })).prices);
    } catch (err) { found = null; }
    pricesFailed = !found;
    if (found) {
      asked.forEach((_, id) => pricesAsked.delete(id));
      unread().filter((it) => asked.has(it.card.scryfall_id)).forEach((it) => { it.card.prices = found[it.card.scryfall_id] || {}; });
      if (same()) saveDraft();
    }
    drawTally(); drawSummary();
  }
  function worthText() {
    const worth = valueText();
    return worth || (pricesFailed && unread().length ? 'prices could not be read' : '');
  }
  function listValue(items) {
    const waits = new Set(unread());
    let amount = 0, priced = 0, unpriced = 0, missing = 0;
    (items || []).forEach((it) => {
      const n = Math.max(1, it.quantity || 1), v = linePrice(it);
      if (waits.has(it)) missing += n; else if (v == null) unpriced += n; else { priced += n; amount += v * n; }
    });
    return priced ? { amount: Math.round(amount * 100) / 100, currency: 'USD', priced, unpriced, unread: pricesFailed ? missing : 0 } : null;
  }

  function showTab(id, opts) {
    if (state.tab === 'camera') { state.continuous = false; state.watching = false; stopCamera(); }
    const panel = $('#panel');
    panel.style.minHeight = id === state.tab && id === 'sessions' ? panel.offsetHeight + 'px' : '';
    state.tab = id;
    root.querySelectorAll('[role=tab]').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.tab === id)));
    panel.textContent = '';
    ({ camera: renderCamera, type: renderType, list: renderList, sessions: renderSessions })[id](panel);
    if (opts && opts.focus && id === 'type') { const inp = $('#type-input'); if (inp) { try { inp.focus(); } catch (e) {  } } }
  }

  const scanOpts = {
    setLock: () => (getSetLock() || '').toUpperCase(),
    foil: () => !!getFoilDefault(),
    setSetLock: (code) => setSetLock(code),
    setFoil: (on) => setFoilDefault(on),
  };
  const SET_CODE = /^[A-Z0-9]{2,6}$/;

  const SET_HELP = 'Set code, blank for any';
  function renderScanOptions() {
    const bar = h('div', { class: 'scan-opts', role: 'group', 'aria-label': 'Scan options' });
    const input = h('input', { type: 'text', id: 'set-lock', maxlength: '6', autocapitalize: 'characters', autocomplete: 'off',
      spellcheck: 'false', placeholder: 'Any', title: SET_HELP, 'aria-describedby': 'set-lock-help', value: scanOpts.setLock() });
    const help = h('span', { id: 'set-lock-help', class: 'sr', text: SET_HELP });
    const clear = h('button', { type: 'button', class: 'clear icon-only secondary', 'aria-label': 'Clear set', title: 'Clear set',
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
    const sw = h('button', { type: 'button', id: 'foil-switch', class: 'ui-chip', 'aria-pressed': scanOpts.foil() ? 'true' : 'false',
      title: 'Count cards as foil unless the card says otherwise',
      onclick: () => { const on = sw.getAttribute('aria-pressed') !== 'true'; sw.setAttribute('aria-pressed', on ? 'true' : 'false'); scanOpts.setFoil(on); } },
      'Foil');
    bar.append(field, help, sw);
    if (!PICTURES) {
      const auto = h('button', { type: 'button', id: 'auto-switch', class: 'ui-chip', 'aria-pressed': state.continuous ? 'true' : 'false',
        title: phoneCamera() ? 'Scan with the phone camera, adding cards as they are read' : null,
        onclick: () => {
          if (phoneCamera()) openPhoneCamera(true);
          else if (state.continuous) stopContinuous();
          else if (state.noCamera || !startContinuous()) setStatus(state.noCamera || 'Open the camera first to scan continuously.');
        } },
        'Auto');
      document.addEventListener('scan:continuous', (e) => {
        auto.setAttribute('aria-pressed', e.detail && e.detail.on ? 'true' : 'false');
        const sh = $('#shutter'); if (sh) sh.classList.toggle('live', !!(e.detail && e.detail.on));
      }, camSignal());
      bar.append(auto);
    }
    applySet();
    return bar;
  }

  const phoneCamera = () => !PICTURES && !!(window.MtgNative && typeof window.MtgNative.openCamera === 'function');
  function openPhoneCamera(auto) {
    const n = window.MtgNative;
    if (!n) return;
    if (auto && typeof n.openCameraAuto === 'function') n.openCameraAuto(); else n.openCamera();
  }

  let camListeners = null;
  const camSignal = () => ({ signal: camListeners ? camListeners.signal : undefined });

  function renderCamera(panel) {
    stopCamera();
    if (camListeners) camListeners.abort();
    camListeners = new AbortController();
    const app = phoneCamera();
    const video = app
      ? h('button', { type: 'button', class: 'phone-cam', id: 'open-phone-camera', onclick: () => openPhoneCamera(false) },
        h('span', { class: 'cap' }, cameraIcon(), 'Open the phone camera'))
      : h('video', { playsinline: true, autoplay: true, muted: true });
    const torch = h('button', { type: 'button', class: 'oncam torch', id: 'torch', hidden: true, 'aria-pressed': 'false',
      'aria-label': 'Flash', title: 'Flash',
      onclick: () => setTorch(!getTorch()).then(() => torch.setAttribute('aria-pressed', getTorch() ? 'true' : 'false')) },
      icon('sun'), h('span', { class: 'lbl', text: 'Flash' }));
    const glare = h('p', { class: 'notice warn', id: 'glare-hint', role: 'status', hidden: true }, 'Glare: tilt the card away from the light');
    const guide = h('div', { class: 'guide', id: 'scan-guide' }, PICTURES ? null : h('div', { class: 'title' }),
      h('span', { class: 'grip', 'aria-hidden': 'true' }));
    const areaBtn = h('button', { type: 'button', class: 'oncam area-btn', id: 'area-btn', 'aria-pressed': 'false', 'aria-label': 'Scan area', hidden: app,
      title: 'Move or resize the scan area', onclick: () => editArea(true) }, icon('scan'), h('span', { class: 'lbl', text: 'Scan area' }));
    const zoom = h('div', { class: 'zoom-chips', id: 'zoom-chips', role: 'group', 'aria-label': 'Zoom', hidden: true });
    const settingsBtn = PICTURES ? h('button', { type: 'button', class: 'oncam cam-settings-btn', id: 'settings-btn', 'aria-label': 'Camera settings',
      title: 'Camera settings', 'aria-haspopup': 'dialog', onclick: () => openSettings() }, icon('settings')) : null;
    const cam = h('div', { class: 'camera' + (PICTURES ? ' pictures' : '') + (app ? ' app' : ''), id: 'camera' }, video, guide,
      h('div', { class: 'flash', id: 'flash' }), renderTally(), torch, settingsBtn, areaBtn, zoom);
    const areaBar = renderAreaBar();
    placeGuide(guide);
    bindPinch(cam);
    if (PICTURES) {
      renderPictureCamera(panel, cam, video, [areaBar, glare]);
      return;
    }
    const hint = h('p', { class: 'cam-hint', id: 'cam-hint', text: app ? 'Tap the shutter to scan with the phone camera, with its torch and zoom.'
      : 'Hold the camera about 15 cm (6 in) from the card, the card in the frame and its name in the dashed box.' });
    const status = h('p', { class: 'muted', id: 'cam-status', role: 'status', text: '' });
    const file = h('input', { type: 'file', accept: 'image/*', id: 'photo-file', class: 'sr',
      onchange: (e) => scanPicked(e.target) });
    const shutterLabel = app ? 'Scan with the phone camera' : 'Scan card';
    const shutter = h('button', { class: 'shutter', id: 'shutter', title: shutterLabel, 'aria-label': shutterLabel,
      onclick: () => (app ? openPhoneCamera(false) : captureFrame(video)) }, cameraIcon(), h('span', { class: 'sr', text: shutterLabel }));
    const controls = h('div', { class: 'controls' },
      h('label', { class: 'btn ctl tight', for: 'photo-file', title: 'Scan a photo from your pictures' }, file, icon('image'), h('span', { text: 'Photo' })), shutter);
    const options = renderScanOptions();
    panel.append(h('div', { class: 'cam-panel' }, options, cam, areaBar, glare, renderToast(), hint, status, h('div', { id: 'result' }), controls));
    if (state.ocrState === 'missing') {
      status.textContent = 'On-device text recognition is not installed on this gateway; use Photo or Type, or ask the owner to run the asset fetch step.';
    }
    const camCtl = h('div', { class: 'cam-ctl', id: 'cam-ctl', hidden: true });
    cam.after(camCtl);
    status.after(renderUnidentified());
    if (app) { if (cfg.ocr) ensureOcr(); }
    else startCamera(video).then(() => { if (cfg.ocr) ensureOcr(); });
    if (state.pending) showResult(state.pending);
    else if (state.miss) showMiss(state.miss);
  }

  function renderPictureCamera(panel, cam, video, under) {
    const file = h('input', { type: 'file', accept: 'image/*', id: 'photo-file', class: 'sr',
      onchange: (e) => { closeSettings(); scanPicked(e.target); } });
    const bar = h('div', { class: 'added-bar', id: 'added-bar' },
      h('div', { class: 'txt' }, h('div', { class: 'what' }), h('span', { class: 'ui-lbl orange doubt', hidden: true, text: 'Check it' }),
        h('p', { class: 'muted', id: 'cam-status', role: 'status', text: '' })),
      h('div', { class: 'ends' }, h('button', { type: 'button', id: 'change-card', class: 'secondary tight', hidden: true, onclick: () => changeAdded() }, 'Change'),
        h('button', { type: 'button', id: 'undo-card', class: 'secondary tight', hidden: true, onclick: undoAdded }, 'Undo')));
    panel.append(h('div', { class: 'cam-panel pictures' }, cam, ...under, bar, h('div', { id: 'result' }), renderSettings(file)));
    drawAdded();
    applySaturation();
    fitCamera(true);
    window.addEventListener('resize', () => fitCamera(false), camSignal());
    startCamera(video);
    if (state.miss) showMiss(state.miss);
  }
  function fitCamera(scroll) {
    const cam = $('#camera'); if (!cam || !cam.classList.contains('pictures')) return;
    const bar = cam.classList.contains('editing') ? $('#area-bar') : $('#added-bar');
    const top = document.querySelector('.topbar');
    const topH = top ? top.getBoundingClientRect().height : 0;
    const tabs = root.querySelector('.tabs');
    const tabbar = document.querySelector('.tabbar');
    const tb = tabbar ? tabbar.getBoundingClientRect() : null;
    const below = tb && tb.height && tb.top > window.innerHeight / 2 ? window.innerHeight - tb.top : 0;
    const free = window.innerHeight - topH - (tabs ? tabs.offsetHeight + 8 : 0) - (bar ? bar.offsetHeight : 0) - below - 24;
    const sticky = !!tabs && getComputedStyle(tabs).position === 'sticky';
    const lead = topH + (sticky ? tabs.offsetHeight + 16 : 0);
    if (!scroll && cam.getBoundingClientRect().top < lead - 1) scroll = true;
    const room = window.innerHeight - cam.getBoundingClientRect().top - (bar ? bar.offsetHeight + 8 : 0) - below - 12;
    if (!scroll && room < 260) scroll = true;
    cam.style.height = Math.max(260, Math.round(scroll ? free : Math.min(free, room))) + 'px';
    if (scroll && tabs) {
      const r = cam.getBoundingClientRect();
      const end = r.bottom + (bar ? bar.offsetHeight + 8 : 0);
      const target = sticky
        ? r.top + window.scrollY - topH - tabs.offsetHeight - 16
        : tabs.getBoundingClientRect().top + window.scrollY - topH - 8;
      if (end > window.innerHeight - below || r.top < lead - 1) window.scrollTo(0, Math.max(0, target));
      const now = cam.getBoundingClientRect().top;
      const fit = window.innerHeight - now - (bar ? bar.offsetHeight + 8 : 0) - below - 12;
      cam.style.height = Math.max(260, Math.round(Math.min(fit, free + 200))) + 'px';
    }
    placeGuide($('#scan-guide'));
  }
  function applySaturation() {
    const v = $('#camera video'); if (v) v.style.filter = state.saturation === 1 ? '' : 'saturate(' + state.saturation + ')';
  }
  function renderSettings(file) {
    const pct = (v) => Math.round(v * 100) + '%';
    const out = h('output', { text: pct(state.saturation) });
    const sat = h('input', { type: 'range', min: String(SAT_MIN), max: String(SAT_MAX), step: '0.05', value: String(state.saturation),
      'aria-label': 'Saturation', id: 'saturation',
      oninput: (e) => { state.saturation = parseFloat(e.target.value) || 1; out.textContent = pct(state.saturation); applySaturation(); },
      onchange: () => saveDeviceChoices() });
    const reset = h('button', { type: 'button', class: 'reset icon-only secondary', 'aria-label': 'Reset saturation', title: 'Reset saturation',
      onclick: () => { state.saturation = 1; sat.value = '1'; out.textContent = pct(1); applySaturation(); saveDeviceChoices(); } }, icon('undo'));
    return h('div', { class: 'cam-settings', id: 'cam-settings', hidden: true },
      h('div', { class: 'bh' }, h('h2', { text: 'Camera settings' })),
      h('div', { class: 'body' }, h('div', { class: 'scan' },
        h('div', { class: 'cam-ctl', id: 'cam-ctl', hidden: true }),
        h('div', { class: 'cam-ctl' }, h('label', { class: 'ctl' }, h('span', { class: 'ico', 'aria-hidden': 'true' }, icon('image')),
          h('span', { class: 'lbl', text: 'Saturation' }), sat, out, reset)),
        renderScanOptions(),
        h('div', { class: 'set-acts' },
          h('label', { class: 'btn', for: 'photo-file', title: 'Scan a photo from your pictures' }, file, icon('image'), h('span', { text: 'Scan a photo' })),
          h('button', { type: 'button', onclick: () => { closeSettings(); showTab('type', { focus: true }); } }, icon('edit'), h('span', { text: 'Type a name' }))))),
      h('div', { class: 'acts' }, h('button', { type: 'button', class: 'primary', id: 'settings-done', 'data-cancel': '' }, 'Done')));
  }
  let settings = null;
  function openSettings() {
    const node = $('#cam-settings'); if (!node || settings) return;
    syncCameraUi();
    settings = window.MtgBox.openElement(node, { returnFocus: $('#settings-btn'), onClose: () => { settings = null; state.changing = false; } });
    state.changing = true;
  }
  function closeSettings() { if (settings && window.MtgBox.current() === settings) window.MtgBox.close(); }

  function renderToast() {
    const text = h('span', { class: 'txt' });
    const undo = h('button', { type: 'button', class: 'btn undo tight', onclick: () => { if (!undoLastAdd()) hide(); } }, 'Undo');
    const toast = h('div', { class: 'notice added-note', id: 'auto-toast', role: 'status', hidden: true }, text, undo);
    let timer = null;
    const letRowFlow = (on) => { const row = $('.controls'); if (row) row.classList.toggle('flow', on); };
    const hide = () => { toast.hidden = true; letRowFlow(false); };
    const show = (msg, canUndo, ms) => {
      text.textContent = msg; undo.hidden = !canUndo; toast.hidden = false; letRowFlow(false); inView(toast);
      if (toast.isConnected && toast.getBoundingClientRect().bottom > footOf()) { letRowFlow(true); inView(toast); }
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

  function renderUnidentified() {
    const count = h('span', { class: 'badge danger', text: '0' });
    const list = h('ul', { class: 'ui-lines unid-list', id: 'unid-list' });
    const tray = h('div', { class: 'unid-tray', hidden: true }, h('p', { class: 'muted', text: 'Cards the scanner could not place. Tap a suggestion, or type the name.' }), list);
    const toggle = h('button', { type: 'button', class: 'btn-outline-danger unid-toggle', id: 'unid-toggle', 'aria-expanded': 'false', hidden: true,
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
        (u.suggestions || []).slice(0, 4).forEach((name) => chips.append(h('button', { type: 'button',
          onclick: () => { dropUnidentified(u); pickName(name); } }, name)));
        const typeBtn = h('button', { type: 'button', class: 'typebtn', onclick: () => {
          dropUnidentified(u); showTab('type');
          const inp = $('#type-input'); if (inp) { inp.value = u.text || ''; inp.dispatchEvent(new Event('input')); inp.focus(); }
        } }, 'Type the name');
        const dismiss = h('button', { type: 'button', class: 'dismiss icon-only', 'aria-label': 'Dismiss', title: 'Dismiss', onclick: () => dropUnidentified(u) }, icon('x'));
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
      const reset = h('button', { type: 'button', class: 'reset icon-only secondary', 'aria-label': 'Reset ' + sp.label.toLowerCase(), title: 'Reset ' + sp.label.toLowerCase(),
        onclick: () => { const v = sp.reset(r); input.value = String(v); out.textContent = sp.fmt(v); setCamera({ [sp.key]: v }); } }, icon('undo'));
      box.append(h('label', { class: 'ctl' }, h('span', { class: 'ico', 'aria-hidden': 'true' }, icon(sp.ico)),
        h('span', { class: 'lbl', text: sp.label }), input, out, reset));
    });
    box.hidden = !box.children.length;
  }

  const READY = 'Ready. Hold the card flat and tap Scan.';
  function cameraOff(reason) {
    if (!reason && state.noCamera) setStatus(!PICTURES && state.ocrState === 'ready' ? READY : '');
    state.noCamera = reason;
    const off = !!reason;
    const sh = $('#shutter'); if (sh) sh.hidden = off;
    const hint = $('#cam-hint'); if (hint) hint.hidden = off;
    if (off) setStatus(reason);
  }
  async function startCamera(video) {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      cameraOff('This browser cannot open the camera here; use the Photo button.');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1440 } }, audio: false,
      });
      if (state.stream || state.tab !== 'camera' || !video.isConnected || document.hidden) { stream.getTracks().forEach((t) => t.stop()); return; }
      state.stream = stream;
      cameraOff('');
      video.srcObject = state.stream;
      await video.play().catch(() => {});
      syncCameraUi();
      if (PICTURES) startWatching(video);
    } catch (err) {
      cameraOff('Camera unavailable: ' + cameraProblem(err) + '. Use the Photo button or type the name.');
      syncCameraUi();
    }
  }
  function stopCamera() {
    if (state.stream) { state.stream.getTracks().forEach((t) => t.stop()); state.stream = null; }
    state.torch = false;
  }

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
  function syncCameraUi() {
    const tb = $('#torch');
    if (tb) { tb.hidden = !torchSupported(); tb.setAttribute('aria-pressed', getTorch() ? 'true' : 'false'); }
    const box = $('#cam-ctl'); if (box) renderCameraControls(box);
  }
  let touched = 0;
  ['wheel', 'touchmove', 'pointerdown', 'keydown'].forEach((t) => document.addEventListener(t, () => { touched += 1; }, { capture: true, passive: true }));
  let scrolls = 0;
  const TURNS = ['PageUp', 'PageDown', 'Home', 'End', 'ArrowUp', 'ArrowDown', ' '];
  const turn = () => { scrolls += 1; };
  ['wheel', 'touchmove'].forEach((t) => document.addEventListener(t, turn, { capture: true, passive: true }));
  document.addEventListener('keydown', (e) => { if (TURNS.includes(e.key)) turn(); }, true);
  document.addEventListener('pointerdown', (e) => { if (e.target === document.documentElement) turn(); }, true);
  const placeNow = () => ({ scrolls, y: window.scrollY });
  const leftPlace = (at) => at.scrolls !== scrolls && Math.abs(window.scrollY - at.y) > 1;
  const reveal = (el, looks = 3, since = touched) => {
    if (document.activeElement !== el || since !== touched) return;
    const boxed = document.documentElement.classList.contains('mtgbox-open'), r = el.getBoundingClientRect();
    if (!boxed && (r.top < headOf() || r.bottom > footOf())) window.scrollBy({ top: r.top - headOf() - r.height / 2, behavior: 'instant' });
    if (boxed || looks > 1) setTimeout(() => reveal(el, boxed ? looks : looks - 1, boxed ? touched : since), 80);
  };
  const live = (find) => ({ get isConnected() { return !!find(); }, focus: (o) => { const el = find(); if (el) { el.focus(o); if (el.nodeType) reveal(el); } } });
  const unfocused = () => !document.activeElement || document.activeElement.matches('body, #main');
  let lastClick = null;
  document.addEventListener('click', (e) => { lastClick = { x: e.clientX, y: e.clientY, at: Date.now(), byHand: e.detail > 0 }; }, true);
  function noSecondTap() {
    const first = lastClick; if (!first || !first.byHand) return;
    const stop = (e) => {
      if (Math.abs(e.clientX - first.x) < 40 && Math.abs(e.clientY - first.y) < 40) { e.preventDefault(); e.stopImmediatePropagation(); }
      else drop();
    };
    const drop = () => ['mousedown', 'click'].forEach((t) => window.removeEventListener(t, stop, true));
    ['mousedown', 'click'].forEach((t) => window.addEventListener(t, stop, true));
    setTimeout(drop, Math.max(0, first.at + 500 - Date.now()));
  }
  function askConfirm(anchor, title, text, word, onYes) {
    let said = false;
    window.MtgBox.confirm({ title, text, ok: word, danger: true, focus: 'cancel', returnFocus: anchor,
      onOk: () => { if (!said) { said = true; noSecondTap(); onYes(); } } });
  }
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
    if (state.ocrState === 'loading' && ocrLoading) { await ocrLoading; return state.ocr; }
    ocrLoading = loadOcr();
    await ocrLoading;
    return state.ocr;
  }
  const OCR_STEPS = ['script', 'loading tesseract core', 'initializing tesseract', 'loading language traineddata', 'initializing api'];
  function ocrProgress(step, progress) {
    const i = OCR_STEPS.indexOf(step);
    if (i < 0 || state.ocrState !== 'loading') return;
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
      if (!scanning() && !PICTURES) setStatus(phoneCamera() ? '' : state.noCamera || READY);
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

  function guideGeometry(video, el) {
    const vw = video.videoWidth, vh = video.videoHeight;
    const ew = el.clientWidth, eh = el.clientHeight;
    const scale = Math.max(ew / vw, eh / vh);
    const offX = (ew - vw * scale) / 2, offY = (eh - vh * scale) / 2;
    const guide = el.querySelector && el.querySelector('.guide');
    if (guide && guide.offsetWidth) {
      const r = guide.getBoundingClientRect(), c = el.getBoundingClientRect();
      return { scale, offX, offY, gw: r.width, gh: r.height, gx: r.left - c.left, gy: r.top - c.top };
    }
    const gw = ew * GUIDE_WIDTH, gh = gw * 88 / 63;
    return { scale, offX, offY, gw, gh, gx: (ew - gw) / 2, gy: (eh - gh) / 2 };
  }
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
    const hist = new Uint32Array(256); for (let i = 0; i < n; i++) hist[gray[i] | 0]++;
    let acc = 0, p2 = 0, p98 = 255;
    for (let v = 0; v < 256; v++) { acc += hist[v]; if (acc >= n * 0.02) { p2 = v; break; } }
    acc = 0; for (let v = 255; v >= 0; v--) { acc += hist[v]; if (acc >= n * 0.02) { p98 = v; break; } }
    const span = Math.max(1, p98 - p2);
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
    t = t.replace(/^[^A-Za-z]+/, '');
    t = t.replace(/[\s,\-\/.']+/g, (m, at) => (at + m.length === t.length ? '' : m));
    t = t.replace(/^[a-z]\s+(?=[A-Z0-9])/, '').replace(/^[a-z](?=[A-Z])/, '');
    t = t.replace(/(\s[0-9A-Za-z]){1,3}$/, (m) => (/^(\s+[A-Z])+$/.test(m) || /\d/.test(m) ? '' : m));
    return t.trim();
  }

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

  function infoRegionOf(gx, gy, gw, gh) {
    return { x: gx + gw * 0.03, y: gy + gh * 0.925, w: gw * 0.44, h: gh * 0.06 };
  }
  function infoRegion(video, el) { const g = guideRegion(video, el); return infoRegionOf(g.x, g.y, g.w, g.h); }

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

  const setSetLock = (code) => { state.setLock = String(code || '').trim().toLowerCase().replace(/[^a-z0-9]/g, '').slice(0, 6); saveOptions(); };
  const getSetLock = () => state.setLock;
  const setFoilDefault = (on) => { state.foilDefault = !!on; saveOptions(); };
  const getFoilDefault = () => state.foilDefault;

  function guideRegion(video, el) {
    const g = guideGeometry(video, el);
    return { x: (g.gx - g.offX) / g.scale, y: (g.gy - g.offY) / g.scale, w: g.gw / g.scale, h: g.gh / g.scale };
  }
  function flatTitleRegion(w, h) { return { x: w * 0.07, y: h * 0.035, w: w * 0.835, h: h * 0.085 }; }

  function flattenCard(source, rect) {
    if (!G || window.__scanNoFlatten) return null;
    try { return G.flattenCard(source, rect) || (rect ? G.flattenCard(source, null) : null); } catch (e) { return null; }
  }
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
      state.noCardFrames = 0;
      const plain = state.continuous ? null : { source: frame, region: titleRegion(video, cam), info: infoRegion(video, cam) };
      const r = flatRegions(flat); await scanRegion(flat.canvas, r.title, r.info, flat, plain); return;
    }
    if (state.continuous) { await noOutlineFrame(frame, guideRegion(video, cam)); return; }
    await scanRegion(frame, titleRegion(video, cam), infoRegion(video, cam), null);
  }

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

  function scanPicked(input) {
    const picked = input.files[0];
    input.value = '';
    if (picked) scanFile(picked);
  }
  async function scanFile(file) {
    const url = URL.createObjectURL(file);
    try {
      const c = await photoCanvas(file, url);
      if (!c) { setStatus(unreadablePhoto(file)); return; }
      state.lastPicture = { w: c.width, h: c.height };
      if (PICTURES) {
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
      const flat = flattenCard(c, null);
      const plain = { source: c, region: { x: c.width * 0.06, y: c.height * 0.035, w: c.width * 0.72, h: c.height * 0.085 },
        info: infoRegionOf(0, 0, c.width, c.height) };
      if (flat) { const r = flatRegions(flat); await scanRegion(flat.canvas, r.title, r.info, flat, plain); return; }
      await scanRegion(plain.source, plain.region, plain.info, null);
    } catch (e) {
      setStatus('Could not read that photo: ' + ((e && e.message) || e) + '.');
    } finally { URL.revokeObjectURL(url); }
  }

  function unreadablePhoto(file) {
    const heic = /hei[cf]/i.test((file && file.type) || '') || /\.hei[cf]$/i.test((file && file.name) || '');
    return heic
      ? 'This photo is in HEIC format, which this browser cannot open. Choose a JPEG or PNG picture, or use the camera.'
      : 'Could not open that picture. Choose a JPEG or PNG photo, or use the camera.';
  }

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

  function glareOf(source, region) {
    if (!G) return 0;
    try {
      const c = document.createElement('canvas');
      c.width = Math.max(1, Math.round(region.w / 4)); c.height = Math.max(1, Math.round(region.h / 4));
      c.getContext('2d').drawImage(source, region.x, region.y, region.w, region.h, 0, 0, c.width, c.height);
      return G.glareRatio(c);
    } catch (e) { return 0; }
  }

  function turned(source) {
    const c = document.createElement('canvas'); c.width = source.width; c.height = source.height;
    const ctx = c.getContext('2d'); ctx.translate(c.width, c.height); ctx.rotate(Math.PI); ctx.drawImage(source, 0, 0);
    return c;
  }
  async function readTitle(source, region, flat) {
    const once = async (src, r) => {
      const strip = preprocess(src, r || region);
      const ocr = await recognize(strip, 'title');
      const text = cleanOcr(ocr.text);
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

  async function scanRegion(source, region, info, flat, plain, opts) {
    const guide = !!(opts && opts.guide), listStays = sameList();
    const cam = $('#camera'); const shutter = $('#shutter');
    cam && cam.classList.add('busy'); if (shutter) shutter.disabled = true;
    setStatus('Reading the card name…');
    try {
      const read = await readTitle(source, region, flat);
      source = read.source;
      const { strip, ocr } = read;
      const sharpness = sharpnessOf(strip);
      const blurHint = flat && read.weak && sharpness < SHARP_MIN ? BLUR_HINT : '';
      const glare = glareOf(source, region);
      const glareHint = glare >= T.glare_ratio ? ' Glare on the card: tilt it away from the light.' : '';
      const text = cleanOcr(ocr.text);
      if (text.length < 3 && flat && flat.sideways && plain) return await scanRegion(plain.source, plain.region, plain.info, null);
      if (guide && (text.length < 3 || (ocr.confidence != null && ocr.confidence < T.min_ocr_confidence))) {
        guideNothing(); return;
      }
      if (text.length < 3) {
        setStatus(flat
          ? 'Found the card but could not read its name.' + (glareHint || blurHint || ' Hold it steady in good light, a little further away if the picture is blurred.')
          : 'Could not find the card’s edges or read a name.' + (glareHint || ' Lay the card on a plain background that contrasts with its border (a light one for a black-bordered card), name at the top, and keep it inside the frame.'));
        return;
      }
      if (state.continuous) {
        state.stats.frames++;
        if (ocr.confidence != null && ocr.confidence < T.min_ocr_confidence) {
          state.stats.skipped++;
          keepUnidentified({ status: 'not_found', card: null, suggestions: [],
            ocr: { text, confidence: ocr.confidence, strip: strip.toDataURL('image/png'), info: null } }, glareHint || blurHint);
          return;
        }
      }
      setStatus('Reading the set and number…');
      const infoRead = await readInfoLine(source, info);
      const req = cardRequest(text, infoRead);
      const readKey = JSON.stringify(req);
      if (flat && window.ScanArt) { const ah = window.ScanArt.hashCard(source); if (ah) req.art_hash = ah; }
      let res;
      if (state.continuous && state.lastRead && state.lastRead.key === readKey) {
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
      if (!listStays()) { setStatus(''); return; }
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

  async function loadPrints(oracleId) {
    const out = await api('/scan/api/prints?oracle_id=' + encodeURIComponent(oracleId || ''), 'GET');
    return out.cards || [];
  }
  function foilChoices(card) {
    const f = (card && card.finishes) || [];
    if (!f.length) return { foil: true, nonfoil: true };
    return { foil: f.includes('foil') || f.includes('etched'), nonfoil: f.includes('nonfoil') };
  }
  function takeCard(x, card) {
    const can = foilChoices(card), special = finishOf(x) !== 'nonfoil';
    x.card = card;
    if (!can.nonfoil) x.foil = true; else if (!can.foil) x.foil = false; else if (special) x.foil = true;
    settleFinish(x);
  }
  function choosePrinting(target, print) {
    if (!target || !target.card || !print || !print.scryfall_id) return false;
    if (target.card.oracle_id) { if (target.card.oracle_id !== print.oracle_id) return false; }
    else if (print.name !== target.card.name) return false;
    takeCard(target, print);
    target.status = 'printing';
    target.note = 'printing chosen by hand';
    const merged = lineChanged(target);
    emit('printing', { name: print.name, set: print.set, collector_number: print.collector_number, foil: target.foil, merged });
    return true;
  }
  function lineChanged(target) {
    const i = state.items.indexOf(target);
    if (i < 0) return false;
    const twin = state.items.find((it) => it !== target && it.card && target.card
      && it.card.scryfall_id === target.card.scryfall_id && finishOf(it) === finishOf(target)
      && it.quantity + target.quantity <= MAX_COPIES);
    if (twin) {
      capMarks(target); capMarks(twin);
      const had = inBinder(target);
      twin.quantity += target.quantity; state.items.splice(i, 1);
      if (target.status === 'printing' || target.set_named) twin.set_named = true;
      if (had) markInBinder(twin, had);
      joined.set(target, twin);
      state.autoAdded.forEach((rec) => { if (rec.item === target) rec.item = twin; });
    }
    state.dirty = true; saveDraft(); renderBadge();
    return !!twin;
  }
  function setFoil(target, on) {
    if (!target) return false;
    const can = foilChoices(target.card);
    if (on && !can.foil) return false;
    if (!on && !can.nonfoil) return false;
    target.foil = !!on;
    target.finish = undefined;
    settleFinish(target);
    lineChanged(target);
    return true;
  }

  function placeGuide(guide) {
    const a = clampArea(state.area);
    guide.style.left = (a.x * 100) + '%';
    guide.style.top = (a.y * 100) + '%';
    guide.style.width = (a.w * 100) + '%';
  }
  function renderAreaBar() {
    const done = h('button', { type: 'button', class: 'done', onclick: () => editArea(false) }, 'Done');
    const reset = h('button', { type: 'button', onclick: () => {
      state.area = Object.assign({}, AREA_DEFAULT); saveDeviceChoices();
      const g = $('#scan-guide'); if (g) placeGuide(g);
    } }, 'Reset');
    return h('div', { class: 'area-bar panel', id: 'area-bar', hidden: true },
      h('span', { class: 'txt', text: 'Drag the frame to move it; drag its corner to resize. Arrow keys and + − work too.' }), h('div', { class: 'ends' }, reset, done));
  }
  function footOf() {
    const row = $('.controls'), tabs = document.querySelector('.tabbar'), tab = tabs && tabs.getBoundingClientRect();
    const foot = tab && tab.height && tab.top > window.innerHeight / 2 ? tab.top : window.innerHeight;
    return row && getComputedStyle(row).position === 'sticky' ? foot - row.offsetHeight : foot;
  }
  function headOf() {
    const top = document.querySelector('.topbar'), pins = [top, $('.tabs')].map((e) => (e ? e.getBoundingClientRect() : null));
    return Math.max(pins[0] ? pins[0].bottom : 0, pins[1] && pins[1].top <= (pins[0] ? pins[0].bottom : 0) ? pins[1].bottom : 0);
  }
  function inView(el) {
    const guide = $('#scan-guide'); if (!guide || !el.isConnected) return;
    const r = el.getBoundingClientRect(), foot = footOf();
    const head = headOf();
    const room = guide.getBoundingClientRect().top - head - 8, over = r.bottom - foot + 8;
    if (over > 0 && room > 0) window.scrollBy(0, Math.min(over, room));
  }
  let byTab = false;
  document.addEventListener('keydown', (e) => { byTab = e.key === 'Tab'; }, true);
  document.addEventListener('pointerdown', () => { byTab = false; }, true);
  function focusClear(e) {
    const row = $('.controls'), el = e.target.closest('label.btn') || e.target;
    const inside = row && row.contains(el);
    if (!byTab || (inside && getComputedStyle(row).position === 'sticky')) return;
    const tabs = el.closest('.tabs'), top = document.querySelector('.topbar');
    if (tabs) tabs.style.position = 'static';
    const head = tabs ? (top ? top.getBoundingClientRect().bottom : 0) : headOf();
    const r = el.getBoundingClientRect(), room = r.top - head - 8, bar = row && !inside && row.getBoundingClientRect();
    if (r.top < head) window.scrollBy(0, room);
    else if (bar && r.bottom > bar.top && r.top < bar.bottom && room > 0)
      window.scrollBy(0, Math.min(r.bottom - Math.min(bar.top, footOf()) + 8, room));
    if (tabs) tabs.style.position = '';
  }
  root.addEventListener('focusin', focusClear);
  function frameInView(guide) {
    const r = guide.getBoundingClientRect(), head = headOf();
    if (r.top < head || r.bottom > footOf()) window.scrollBy(0, r.top - head - 8);
  }
  function editArea(on) {
    const cam = $('#camera'), guide = $('#scan-guide'), bar = $('#area-bar'), btn = $('#area-btn');
    if (!cam || !guide) return;
    cam.classList.toggle('editing', !!on);
    if (bar) bar.hidden = !on;
    const added = $('#added-bar'); if (added) { added.hidden = !!on; fitCamera(false); }
    if (btn) { btn.setAttribute('aria-pressed', on ? 'true' : 'false'); btn.hidden = !!on; }
    if (on) {
      guide.setAttribute('tabindex', '0'); guide.setAttribute('role', 'application');
      guide.setAttribute('aria-label', 'Scan area. Arrow keys move it, plus and minus resize it.');
      bindArea(cam, guide);
      guide.focus({ preventScroll: true });
      if (bar) inView(bar);
      frameInView(guide);
    } else {
      guide.removeAttribute('tabindex'); guide.removeAttribute('role'); guide.removeAttribute('aria-label');
      if (guide._areaOff) { guide._areaOff(); guide._areaOff = null; }
      saveDeviceChoices();
      if (btn) btn.focus();
      frameInView(guide);
    }
  }
  function bindArea(cam, guide) {
    if (guide._areaOff) return;
    let drag = null;
    const down = (e) => {
      if (!cam.classList.contains('editing')) return;
      const r = cam.getBoundingClientRect();
      drag = { id: e.pointerId, resize: !!(e.target.closest && e.target.closest('.grip')), x0: e.clientX, y0: e.clientY,
        a: clampArea(state.area), W: r.width, H: r.height };
      try { guide.setPointerCapture(e.pointerId); } catch (err) {  }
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
      const step = e.shiftKey ? 0.1 : 0.02; const a = clampArea(state.area);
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

  function grabFrame(video, max) {
    const k = Math.min(1, max / Math.max(video.videoWidth, video.videoHeight));
    const c = document.createElement('canvas');
    c.width = Math.max(1, Math.round(video.videoWidth * k)); c.height = Math.max(1, Math.round(video.videoHeight * k));
    const ctx = c.getContext('2d');
    if (PICTURES && state.saturation !== 1) ctx.filter = 'saturate(' + state.saturation + ')';
    ctx.drawImage(window.__scanFrameOverride ? window.__scanFrameOverride() : video, 0, 0, c.width, c.height);
    const cam = $('#camera');
    const g = cam ? guideRegion(video, cam) : { x: 0, y: 0, w: video.videoWidth, h: video.videoHeight };
    return { canvas: c, guide: { x: g.x * k, y: g.y * k, w: g.w * k, h: g.h * k } };
  }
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
  async function postPicture(path, blob, headers) {
    const resp = await fetch(path, { method: 'POST', credentials: 'same-origin', body: blob,
      headers: Object.assign({ 'X-CSRF-Token': cfg.csrf, 'Content-Type': blob.type || 'image/jpeg' }, headers || {}) });
    let data = null;
    try { data = await resp.json(); } catch (e) { data = { ok: false, error: 'bad_response' }; }
    if (resp.status === 401) {
      location.href = (data && data.login) || '/login?next=/scan';
      throw new Error('signed out');
    }
    if (!resp.ok || !data.ok) {
      const err = new Error((data && data.message) || (data && data.error) || ('HTTP ' + resp.status));
      err.kind = data && data.error; throw err;
    }
    return data;
  }

  function steadyNow(corners, size) {
    const last = state.steady.corners; state.steady.corners = corners;
    if (!last || !corners) { state.steady.n = 0; return false; }
    const d = Math.max(...corners.map((p, i) => Math.hypot(p.x - last[i].x, p.y - last[i].y))) / size;
    state.steady.n = d < STEADY_SHIFT ? state.steady.n + 1 : 0;
    return state.steady.n >= 1;
  }

  function startWatching(video) {
    if (state.watching && state.watched === video) return;
    state.watching = true; state.watched = video;
    const on = () => state.watching && state.watched === video && state.tab === 'camera' && video.isConnected;
    state.steady = { corners: null, n: 0 }; state.guesses = [];
    setStatus('');
    (async () => {
      while (on()) {
        if (!state.pending && !state.miss && !state.changing && !state.identifying && state.stream && video.videoWidth && !document.hidden
          && !($('#camera') || {}).classList.contains('editing')) {
          try { await watchFrame(video, false); } catch (e) {  }
        }
        await sleep(WATCH_GAP_MS);
      }
      if (state.watched === video) state.watching = false;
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

  async function identifyPicture(canvas, flat, opts) {
    opts = opts || {};
    const listStays = sameList();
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
    if (state.tab !== 'camera' || !listStays()) return 'gone';
    const check = !sure || res.printingDoubt || !!res.note;
    return addPicture(res, check) ? (check ? 'unsure' : 'added') : 'undone';
  }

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
  function pictureItem(res) {
    return Object.assign({}, res, { status: res.printingDoubt ? 'exact' : 'printing',
      note: res.printingDoubt ? 'found by its picture; printing not settled'
        : res.check ? 'found by its picture; check it' : 'found by its picture' });
  }
  function addPicture(res, check) {
    const key = lineKey(res);
    if (key === state.rejectedKey) { setStatus('Removed ' + oneName(res.card.name) + '. Move it away to add it again.'); return false; }
    state.lastAutoKey = key; state.rejectedKey = null;
    res.check = !!check;
    state.lastAdded = { res, key, quantity: 1, rec: noteAdded(addItem(pictureItem(res), 1), key, 1) };
    setStatus('');
    drawAdded();
    buzz(check ? [20, 40, 20] : 30);
    emit('auto-added', { name: res.card.name, card: res.card, foil: isFoil(res), total: totalCards(), worth: valueText() });
    return true;
  }
  function noteAdded(item, key, quantity) {
    const rec = { item, key, name: item.name, quantity, at: Date.now() };
    state.autoAdded.push(rec);
    if (state.autoAdded.length > 50) state.autoAdded.shift();
    return rec;
  }
  function takeBack(rec) {
    if (!rec || !inList(rec.item)) return false;
    rec.item.quantity -= rec.quantity;
    if (rec.item.quantity <= 0) state.items.splice(state.items.indexOf(rec.item), 1);
    state.dirty = true; saveDraft(); renderBadge();
    return true;
  }
  function lastInList() {
    const last = state.lastAdded, it = last && last.rec && last.rec.item;
    if (!it) return last;
    if (!inList(it)) return null;
    if (lineKey(it) !== lineKey(last.res)) Object.assign(last.res, { card: it.card, foil: it.foil, finish: it.finish, printingDoubt: false, check: false });
    return last;
  }
  function drawAdded() {
    const bar = $('#added-bar'); if (!bar) return;
    const txt = bar.querySelector('.what'); const change = $('#change-card'); const undo = $('#undo-card');
    const tag = bar.querySelector('.doubt');
    const last = lastInList();
    if (!last) {
      txt.textContent = ''; txt.append(h('span', { class: 'name', text: 'Hold a card inside the frame.' }));
      change.hidden = true; undo.hidden = true; tag.hidden = true; bar.classList.remove('has-card');
      return;
    }
    const c = last.res.card;
    txt.textContent = '';
    txt.append(h('span', { class: 'lead', text: 'Added' }), ' ', h('span', { class: 'name', text: oneName(c.name) }),
      h('span', { class: 'where', text: [(c.set || '').toUpperCase() + ' ' + (c.collector_number || ''), finishOf(last.res) !== 'nonfoil' ? FINISH_LABEL[finishOf(last.res)] : ''].filter((x) => x.trim()).join(' · ') }));
    tag.hidden = !last.res.check;
    change.hidden = false; undo.hidden = false; bar.classList.add('has-card');
  }
  function undoAdded() {
    undoLastAdd();
    state.lastAdded = null;
    drawAdded();
  }
  function changeAdded(edited) {
    const last = lastInList(); if (!last) return;
    const res = edited || Object.assign({}, last.res, { quantity: last.quantity });
    const take = () => {
      takeBack(last.rec);
      const j = state.autoAdded.indexOf(last.rec);
      if (j >= 0) state.autoAdded.splice(j, 1);
    };
    let box = null, saved = false;
    const close = () => { if (box && window.MtgBox.current() === box) window.MtgBox.close(); };
    const body = h('div', { class: 'scan' });
    const draw = () => {
      body.textContent = '';
      const card = pictureCard(res, {
        saveLabel: 'Save', redraw: draw, inBox: true,
        onAdd: (q) => {
          if (saved) return;
          saved = true; noSecondTap();
          take();
          res.check = false;
          const key = lineKey(res);
          state.lastAdded = { res, key, quantity: q, rec: noteAdded(addItem(pictureItem(res), q), key, q) };
          drawAdded(); setStatus('Changed to ' + oneName(res.card.name) + '.'); close();
        },
        onPrintings: () => { close(); openPicker(res, () => changeAdded(res), $('#change-card')); },
        onType: () => { take(); state.lastAdded = null; drawAdded(); close(); showTab('type', { focus: true }); },
      });
      const acts = card.querySelector('.actions'), nodes = [...acts.children].reverse();
      acts.remove();
      body.append(card);
      if (box) box.setActions(nodes);
      return nodes;
    };
    const actions = draw();
    box = window.MtgBox.open({ title: 'Change this card', body, actions, returnFocus: $('#change-card'), onClose: () => { state.changing = false; } });
    box.panel.classList.add('change-sheet');
    box.panel.querySelector('.bx').focus({ preventScroll: true });
    state.changing = true;
  }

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
        said.textContent = cfg.admin ? 'Kept. You can see it under Admin › Card scanner.' : 'Kept for the gateway’s administrator, who can see why it was missed.';
      } catch (err) { keep.disabled = false; said.textContent = 'Could not keep the picture: ' + why(err); }
    } }, 'Keep this picture for the administrator');
    const again = h('button', { type: 'button', class: 'add', onclick: () => { clearResult(); state.holdUntilGone = false; setStatus(''); } }, 'Try again');
    const typeIt = h('button', { type: 'button', class: 'secondary', onclick: () => { clearResult(); showTab('type', { focus: true }); } }, 'Type the name');
    box.append(h('div', { class: 'card result is-not_found', id: 'miss' },
      h('img', { src: url, alt: 'The picture that was looked at', onload: () => setTimeout(() => URL.revokeObjectURL(url), 1000) }),
      h('div', { class: 'meta' }, h('h3', { text: 'No card found' }),
        h('p', { class: 'muted', text: 'Hold the card flat inside the frame, out of glare, and try again, or type its name.' }),
        h('div', { class: 'actions' }, again, typeIt, keep), said)));
    if (box.scrollIntoView) box.scrollIntoView({ block: 'nearest' });
  }

  async function tierOf(res) {
    if (!res || !res.card) return 'failed';
    const ocr = res.ocr || {};
    if (ocr.guide) return 'unsure';
    const asked = String((res.input && res.input.set) || '').toLowerCase();
    if (asked && String(res.card.set || '').toLowerCase() !== asked) return 'unsure';
    const clean = ocr.confidence != null && ocr.confidence >= T.auto_add_confidence && !(ocr.glare >= T.glare_ratio);
    if (!clean || res.conflict || res.printing_not_found || (res.art && res.art.status === 'mismatch')) return 'unsure';
    if (res.status === 'printing') return 'certain';
    if (res.status === 'exact' && await nameIsComplete(res.card.name)) return 'certain';
    return 'unsure';
  }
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

  const NO_CARD_FRAMES = 3;
  function noCardFrame() {
    state.noCardFrames++;
    if (state.noCardFrames >= NO_CARD_FRAMES) { state.lastAutoKey = null; state.rejectedKey = null; }
  }

  const GUIDE_READ_FRAMES = 4;
  const NO_EDGES_HINT = 'Can’t find the card’s edges or a name in the dashed box. Lay the card on a plain background that contrasts with its border (a light one for a black-bordered card), or tap the shutter.';
  let guideOutcome = null;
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
    state.noCardFrames = 0;
    state.lastGuideKey = null;
    const listStays = sameList(), tier = await tierOf(res);
    if (!listStays()) return;
    if (tier === 'certain') {
      const key = lineKey(res);
      if (key === state.lastAutoKey) { setStatus('Still ' + oneName(res.card.name) + '. Show the next card.'); return; }
      if (key === state.rejectedKey) { setStatus('Removed ' + oneName(res.card.name) + '. Move it away to add it again.'); return; }
      state.lastAutoKey = key; state.rejectedKey = null;
      noteAdded(addItem(res, 1), key, 1);
      const where = res.card.set ? ' (' + res.card.set.toUpperCase() + ' ' + res.card.collector_number + ')' : '';
      setStatus('Added ' + oneName(res.card.name) + where + '. Next card, or undo.');
      buzz(30);
      emit('auto-added', { name: res.card.name, card: res.card, foil: isFoil(res), total: totalCards(), worth: valueText() });
      return;
    }
    if (tier === 'unsure') {
      state.pending = res; showResult(res);
      setStatus('Not sure: check this one. Tap Add, or pick another card.' + (glareHint || ''));
      buzz([20, 40, 20]);
      emit('unsure', { name: res.card.name, status: res.status });
      return;
    }
    keepUnidentified(res, glareHint);
  }

  function offerGuideRead(res, glareHint) {
    if (!res.card) { guideNothing(); return; }
    const key = lineKey(res);
    if (key === state.lastGuideKey) {
      guideOutcome = 'still';
      setStatus('Still ' + oneName(res.card.name) + '. Show the next card.');
      return;
    }
    state.lastGuideKey = key; guideOutcome = 'offered';
    state.pending = res; showResult(res);
    setStatus('Can’t find the card’s edges, so this was read from the dashed box. Check it: tap Add, or pick another card.' + (glareHint || ''));
    buzz([20, 40, 20]);
    emit('unsure', { name: res.card.name, status: res.status, guide: true });
  }

  function undoLastAdd() {
    const rec = state.autoAdded.pop();
    if (!rec) return null;
    if (!takeBack(rec)) { setStatus(oneName(rec.name) + ' is no longer in the list, so nothing was removed.'); return null; }
    if (state.lastAutoKey === rec.key) state.lastAutoKey = null;
    state.rejectedKey = rec.key;
    setStatus('Removed ' + oneName(rec.name) + '. Move it away to add it again.');
    emit('undo', { name: rec.name, total: totalCards(), worth: valueText() });
    return rec;
  }

  const FRAME_GAP_MS = 500;
  async function continuousLoop(video) {
    const run = state.autoRun = {};
    while (state.continuous && state.autoRun === run && state.tab === 'camera' && video.isConnected) {
      if (!state.pending && !state.scanning && state.stream && video.videoWidth) {
        state.scanning = true;
        try { await captureFrame(video); } catch (e) {  }
        state.scanning = false;
      }
      await sleep(FRAME_GAP_MS);
    }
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
    box.append(resultCard(res, { onAdd: (q) => { addItem(decided(res), q); state.pending = null; clear(); setStatus('Added. Next card.'); },
      onOther: () => { state.pending = null; clear(); showTab('type'); const inp = $('#type-input'); if (inp) { inp.value = (res.ocr && res.ocr.text) || (res.input && res.input.name) || ''; inp.dispatchEvent(new Event('input')); inp.focus(); } } }));
    if (box.scrollIntoView) box.scrollIntoView({ block: 'nearest' });
  }

  function factsLine(parts) {
    const kept = parts.filter(Boolean);
    return h('div', { class: 'muted' }, h('span', { class: 'ui-dots-w' },
      h('span', { class: 'tx ui-dots balanced' }, ...kept.map((p) => h('span', { text: p })))));
  }

  function resultCard(res, handlers) {
    const card = res.card;
    const qty = h('input', { type: 'number', min: '1', max: '999', value: String(res.quantity || 1), 'aria-label': 'Copies' });
    const steps = stepperFor(qty);
    const meta = h('div', { class: 'meta' });
    if (card) {
      meta.append(h('h3', { text: oneName(card.name) }),
        factsLine([card.type_line, card.set_name]),
        printingLine(card, finishOf(res), () => openPicker(res, handlers.redraw)));
    } else {
      meta.append(h('h3', { text: 'No match' }));
    }
    meta.append(h('div', { class: 'ui-lbl status ' + tone(res.status), text: statusLabel(res) }));
    if (res.note && res.status !== 'fuzzy' && res.status !== 'not_found') meta.append(h('div', { class: 'note', text: res.note }));
    if (res.ocr && res.ocr.guide) meta.append(h('div', { class: 'note', text: 'Read from the dashed box: the card’s edges were not found. Check the name, printing and foil before adding.' }));
    if (res.ocr) meta.append(h('div', { class: 'ocr', text: 'read: ' + res.ocr.text + (res.ocr.confidence != null ? ' (' + Math.round(res.ocr.confidence) + '%)' : '') }));
    if (res.art && res.art.note && res.status !== 'fuzzy') meta.append(h('div', { class: 'muted art-note', text: 'Artwork: ' + res.art.note }));
    if (res.suggestions && res.suggestions.length) {
      const chips = h('div', { class: 'chips' });
      res.suggestions.forEach((name) => chips.append(h('button', { type: 'button', onclick: () => (handlers.onPick || pickName)(name, res) }, name)));
      meta.append(h('div', { class: 'suggest-label', text: 'Did you mean:' }), chips);
    }
    const actions = h('div', { class: 'actions' });
    const wrong = copiesNote();
    if (card) actions.append(steps, h('button', { class: 'add', onclick: () => withCopies(qty, wrong, handlers.onAdd) }, 'Add'));
    actions.append(h('button', { class: 'secondary', onclick: handlers.onOther }, card ? 'Not this card' : 'Type the name'));
    meta.append(actions, wrong);
    const wrap = h('div', { class: 'card result is-' + res.status });
    if (card && card.image_small) wrap.append(h('img', { src: card.image_small, alt: '' }));
    wrap.append(meta);
    return wrap;
  }
  function pictureCard(res, handlers) {
    const card = res.card;
    const redraw = handlers.redraw || (() => showResult(res));
    const printings = handlers.onPrintings || (() => openPicker(res));
    const qty = h('input', { type: 'number', min: '1', max: '999', value: String(res.quantity || 1), 'aria-label': 'Copies',
      onchange: () => { res.quantity = copiesIn(qty) || res.quantity; } });
    const wrong = copiesNote();
    const steps = stepperFor(qty, (v) => { res.quantity = v; });
    const meta = h('div', { class: 'meta' },
      h('h3', { text: oneName(card.name) }),
      factsLine([card.type_line, card.set_name]),
      h('div', { class: 'ui-lbl status ' + tone(res.status), text: statusLabel(res) }));
    if (res.note) meta.append(h('div', { class: 'note', text: res.note }));
    const printRow = h('div', { class: 'sheet-row printing' }, h('span', { class: 'lbl', text: 'Printing' }),
      h('span', { class: 'ui-tag setcode', text: (card.set || '').toUpperCase() + ' ' + (card.collector_number || '') }),
      h('button', { type: 'button', class: 'printings', onclick: printings }, 'Other printings'));
    meta.append(printRow);
    if (res.sameArt && res.sameArt.length > 1) {
      if (res.printingDoubt) meta.append(h('div', { class: 'note', text: 'These printings share this artwork. Tap yours (its set and number are at the bottom left of the card).' }));
      const chips = h('div', { class: 'chips same-art', role: 'group', 'aria-label': 'Printings with this artwork' });
      res.sameArt.forEach((c) => chips.append(h('button', { type: 'button', class: 'ui-chip',
        'aria-pressed': !res.printingDoubt && c.scryfall_id === card.scryfall_id ? 'true' : 'false',
        title: [c.set_name, c.released_at ? String(c.released_at).slice(0, 4) : ''].filter(Boolean).join(', '),
        onclick: () => { takeCard(res, c); res.printingDoubt = false; redraw(); } },
        (c.set || '').toUpperCase() + ' ' + (c.collector_number || ''))));
      meta.append(chips);
    }
    const can = foilChoices(card);
    const fin = h('div', { class: 'ui-seg finish', role: 'group', 'aria-label': 'Finish' });
    [['nonfoil', false], ['foil', true]].forEach(([k, on]) => {
      fin.append(h('button', { type: 'button', 'data-finish': k, 'aria-pressed': (finishOf(res) !== 'nonfoil') === on ? 'true' : 'false',
        disabled: on ? !can.foil : !can.nonfoil, onclick: () => { res.foil = on; res.finish = undefined; redraw(); } }, FINISH_LABEL[k]));
    });
    meta.append(h('div', { class: 'sheet-row' }, h('span', { class: 'lbl', text: 'Finish' }), fin));
    const price = linePrice({ card, foil: res.foil, finish: res.finish, quantity: 1 });
    if (price != null) {
      let money = '';
      try { money = new Intl.NumberFormat(undefined, { style: 'currency', currency: 'USD' }).format(price); } catch (e) { money = ''; }
      if (money) meta.append(h('div', { class: 'muted price', text: money + ' each (Scryfall)' }));
    }
    const others = h('div', { class: 'others', hidden: true },
      h('div', { class: 'suggest-label', text: 'Is it one of these?' }));
    const otherChips = h('div', { class: 'chips' });
    (res.others || []).forEach((o) => otherChips.append(h('button', { type: 'button', onclick: () => {
      takeCard(res, o); res.sameArt = [o]; res.printingDoubt = false; res.status = 'picture_choice'; res.note = '';
      redraw();
    } }, o.name + (o.set ? ' (' + o.set.toUpperCase() + ')' : ''))));
    otherChips.append(h('button', { type: 'button', class: 'typebtn', onclick: handlers.onType }, 'Type the name'));
    others.append(otherChips);
    const notThis = h('button', { type: 'button', class: 'secondary', 'aria-expanded': 'false', onclick: () => {
      others.hidden = !others.hidden; notThis.setAttribute('aria-expanded', others.hidden ? 'false' : 'true');
      if (!others.hidden) others.scrollIntoView({ block: 'nearest' });
    } }, 'Not this card');
    const close = handlers.inBox ? null : h('button', { type: 'button', class: 'close icon-only secondary', 'aria-label': 'Close without adding', title: 'Close without adding', onclick: handlers.onClose }, icon('x'));
    meta.append(h('div', { class: 'sheet-row' }, h('span', { class: 'lbl', text: 'Copies' }), steps), wrong,
      h('div', { class: 'actions' }, h('button', { class: 'add' + (handlers.inBox ? ' primary' : ''), id: 'add-card', onclick: () => withCopies(qty, wrong, handlers.onAdd) },
        handlers.saveLabel || (res.printingDoubt ? 'Add by name' : 'Add')), notThis), others);
    const wrap = h('div', { class: 'card result found is-' + res.status, id: 'found' }, close);
    if (card.image_small) wrap.append(h('img', { src: card.image_small, alt: '' }));
    wrap.append(meta);
    return wrap;
  }

  const copiesIn = (input) => { const v = input.value.trim(), n = parseInt(v, 10); return /^\d{1,3}$/.test(v) && n > 0 ? n : 0; };
  const COPIES_RULE = 'Copies must be a whole number from 1 to ' + MAX_COPIES + '.';
  const copiesNote = () => h('div', { class: 'notice error', role: 'alert', hidden: true });
  function withCopies(input, note, act) {
    const n = copiesIn(input);
    note.hidden = !!n; note.textContent = n ? '' : COPIES_RULE;
    if (n) act(n); else input.focus();
  }
  function printingLine(card, finish, onChange) {
    const line = h('div', { class: 'printing' });
    if (card && card.set) line.append(h('span', { class: 'ui-tag setcode', text: card.set.toUpperCase() + ' ' + (card.collector_number || '') }));
    if (finish !== 'nonfoil') line.append(h('span', { class: 'ui-tag foil', text: FINISH_LABEL[finish] }));
    if (card && onChange) line.append(h('button', { type: 'button', class: 'printings', onclick: onChange }, 'Other printings'));
    return line;
  }

  const hooks = () => window.__scan || {};
  const FINISH_LABEL = { nonfoil: 'Normal', foil: 'Foil', etched: 'Etched' };
  let picker = null;
  function closePicker() { if (picker && window.MtgBox.current() === picker) window.MtgBox.close(); }
  function sizeSwitch() {
    const now = document.documentElement.getAttribute('data-card-size') || 'm';
    const seg = h('span', { class: 'sizeseg', role: 'group', 'aria-label': 'Card size' });
    for (const [k, label] of [['s', 'Small'], ['m', 'Medium'], ['l', 'Large']]) {
      seg.append(h('button', { type: 'button', 'data-card-size-set': k, 'aria-pressed': k === now ? 'true' : 'false',
        'aria-label': label + ' cards', title: label + ' cards' }, k.toUpperCase()));
    }
    return h('div', { class: 'cardsize' }, h('span', { class: 'lbl', 'aria-hidden': 'true', text: 'Card size' }), seg);
  }

  function rowDots(it) {
    let i = state.items.indexOf(it);
    if (i < 0) i = state.items.findIndex((x) => lineKey(x) === lineKey(it));
    return i < 0 ? null : document.querySelector('#items > li[data-index="' + i + '"] .kebab');
  }
  async function openPicker(target, after, back) {
    const from = back || document.activeElement, card = (target && target.card) || {};
    const opener = live(() => (from.isConnected && from !== document.body ? from : target === state.pending ? $('#result .printings') : rowDots(target)));
    let foil = finishOf(target) !== 'nonfoil';
    const grid = h('div', { class: 'tiles', role: 'listbox', 'aria-label': 'Printings of ' + (oneName(card.name) || 'this card') });
    const status = h('p', { class: 'muted pick-status', text: 'Loading printings…' });
    const filter = h('input', { type: 'search', id: 'pick-filter', placeholder: 'Filter by set name or code', 'data-ph': 'Set or code', autocomplete: 'off', 'aria-label': 'Filter by set name or code' });
    const foilSw = h('button', { type: 'button', class: 'ui-chip', 'aria-pressed': foil ? 'true' : 'false',
      onclick: () => { foil = !foil; foilSw.setAttribute('aria-pressed', foil ? 'true' : 'false'); } },
      'Foil');
    const tools = h('div', { class: 'scan' }, h('p', { class: 'muted', text: oneName(card.name) }),
      h('div', { class: 'sheet-tools' }, h('div', { class: 'ui-search' }, icon('search'), filter), foilSw, sizeSwitch()), status);
    const mine = picker = window.MtgBox.open({ title: 'Choose a printing', wide: true, body: h('div', { class: 'scan' }, grid), returnFocus: opener,
      onClose: () => { if (picker === mine) { picker = null; state.changing = false; } } });
    mine.panel.id = 'picker';
    mine.body.before(tools);
    state.changing = true;
    filter.focus();
    let all = [];
    const choose = (p) => {
      const hk = hooks();
      if (!hk.choosePrinting) { status.textContent = 'Could not switch to that printing.'; return; }
      const was = { foil: target.foil, finish: target.finish };
      target.foil = foil;
      if (!foil) target.finish = undefined;
      if (!hk.choosePrinting(target, p)) { Object.assign(target, was); status.textContent = 'Could not switch to that printing.'; return; }
      if (target.picture) { target.status = 'picture_choice'; target.printingDoubt = false; target.note = ''; }
      closePicker();
      if (after) after(p);
      else if (target === state.pending) { showResult(target); setStatus('Printing set to ' + (p.set || '').toUpperCase() + ' ' + (p.collector_number || '') + '.'); }
      else showTab('list');
      if (unfocused()) opener.focus({ preventScroll: true });
    };
    const draw = () => {
      grid.textContent = '';
      const q = filter.value.trim().toLowerCase();
      const shown = all.filter((p) => !q || (p.set || '').toLowerCase().includes(q) || (p.set_name || '').toLowerCase().includes(q)
        || String(p.collector_number || '').toLowerCase() === q);
      shown.forEach((p) => {
        const current = p.scryfall_id === card.scryfall_id;
        const year = p.released_at ? String(p.released_at).slice(0, 4) : '';
        const tile = h('div', { class: 'tile' + (current ? ' current' : ''), role: 'option', tabindex: '0',
          'aria-selected': current ? 'true' : 'false', onclick: () => choose(p),
          onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); choose(p); } } },
          h('span', { class: 'pic' }, p.image_small ? h('img', { src: p.image_small, alt: '', loading: 'lazy' }) : h('span', { class: 'thumb' }),
            current ? h('span', { class: 'tag now', text: 'Current' }) : null),
          h('span', { class: 'ui-tag setcode', text: (p.set || '').toUpperCase() + ' ' + (p.collector_number || '') }),
          h('span', { class: 'setname', text: p.set_name || '' }),
          h('span', { class: 'fin' }, year ? h('span', { class: 'year', text: year }) : null,
            ...(p.finishes || []).map((f) => h('span', { class: 'ui-tag ' + f, text: FINISH_LABEL[f] || f }))));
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
  const TONES = { exact: 'green', printing: 'green', picture: 'green', picture_choice: 'green', fuzzy: 'orange', picture_unsure: 'orange',
    conflict: 'orange', not_found: 'red', ambiguous: 'red', error: 'red' };
  const tone = (status) => TONES[status] || 'plain';
  function printingOf(it) {
    const card = it.card || {};
    if (!card.set) return '';
    return it.status === 'printing' || it.set_named !== false ? card.set.toUpperCase() + ' ' + card.collector_number : 'any printing';
  }
  function statusLabel(res) {
    return { picture: 'Found by its picture', picture_unsure: 'Best match: check it', picture_choice: 'Chosen by hand',
      exact: res.printing_not_found ? 'Matched by name' : 'Exact match', printing: 'Matched by set and number', fuzzy: 'Closest match' + (res.note ? ': ' + res.note : ''),
      ambiguous: 'Several cards match', not_found: 'Not found' + (res.note ? ': ' + res.note : ''),
      deferred: 'Not looked up yet' + (res.note ? ': ' + res.note : ''), error: 'Error',
      conflict: 'The set and number are a different card' + (res.note ? ': ' + res.note : '') }[res.status] || res.status;
  }

  function stepper(down, middle, up, item) {
    const part = (name, cls, act, label) => h('button', { type: 'button', class: cls, role: item ? 'menuitem' : null, 'aria-label': label, title: label, onclick: act }, icon(name));
    return h('div', { class: 'ui-step', role: item ? null : 'group', 'aria-label': item ? null : 'Copies' },
      part('minus', 'minus', down, 'One fewer'), middle, part('plus', 'plus', up, 'One more'));
  }
  function stepperFor(input, onChange) {
    const clamp = (v) => Math.max(1, Math.min(999, v));
    const by = (d) => () => { const v = clamp((parseInt(input.value, 10) || 1) + d); input.value = String(v); if (onChange) onChange(v); };
    return stepper(by(-1), input, by(1));
  }

  const typedRequest = (name, inp) => ({ name, quantity: (inp && inp.quantity) || 1, foil: inp && typeof inp.foil === 'boolean' ? inp.foil : scanOpts.foil() || undefined, finish: inp && inp.finish });
  async function lookUp(req) { return (await api('/scan/api/resolve', 'POST', { cards: [req] })).cards[0]; }
  async function pickName(name, from) {
    let res;
    try { res = await lookUp(typedRequest(name, from && from.input)); }
    catch (err) {
      const said = 'Lookup failed: ' + why(err);
      if (state.tab === 'camera') setStatus(said); else Menu.toast(said, { error: true });
      return;
    }
    if (state.tab === 'camera') { state.pending = res; showResult(res); }
    else showTypeResult(res);
  }

  function setPaste(value) {
    state.paste = value;
    const field = $('#paste-input'); if (field && field.value !== value) field.value = value;
  }
  function dropLine(line) {
    const raw = line.trim(), rows = state.paste.split('\n'), i = rows.findIndex((l) => l.trim() === raw);
    if (raw && i >= 0) { rows.splice(i, 1); setPaste(rows.join('\n').trimStart()); }
  }
  const addedNote = (q, res) => h('div', { class: 'notice ok', text: 'Added ' + q + ' × ' + oneName(res.card.name) + '.' });
  function typeInstead(name) {
    const i = $('#type-input'); if (!i) return;
    i.value = name || ''; i.focus();
  }
  function openLine(line, typed) {
    let node = null;
    const put = (made) => { if (node) node.replaceWith(made); node = made; return made; };
    const show = (res) => put(resultCard(res, {
      onAdd: (q) => { addItem(decided(res), q); dropLine(typed); put(addedNote(q, res)); },
      onOther: () => typeInstead(line.input && line.input.name),
      onPick: async (name) => {
        const asked = line.input || {}, was = node;
        try {
          const found = await lookUp({ name, quantity: asked.quantity, foil: asked.foil, finish: asked.finish, set: asked.set, collector_number: asked.collector_number });
          if (node === was) show(found);
        } catch (err) { Menu.toast('Lookup failed: ' + why(err), { error: true }); }
      },
      redraw: () => show(res) }));
    return show(line);
  }
  function renderType(panel) {
    const input = h('input', { type: 'text', id: 'type-input', placeholder: 'Card name…', autocomplete: 'off', autocapitalize: 'words',
      enterkeyhint: 'search', 'data-suggest': 'cards', 'data-suggest-rich': true });
    const lookup = async (name) => {
      if (!name.trim()) return;
      const box = $('#typed-card'); box.textContent = 'Looking up…';
      try { showTypeResult(await lookUp(typedRequest(name.trim()))); }
      catch (err) { box.textContent = 'Lookup failed: ' + why(err); }
    };
    input.addEventListener('suggest:pick', (e) => lookup(e.detail.name));
    const ta = h('textarea', { id: 'paste-input', class: 'cardlines', placeholder: 'Or paste a list, one card per line:\n2 Sol Ring (CMR) 472\n1 Aesi, Tyrant of Gyre Strait',
      oninput: () => { state.paste = ta.value; } });
    ta.value = state.paste;
    const pasteBtn = h('button', { class: 'primary resolve-list', disabled: state.resolving > 0, onclick: async () => {
      if (state.resolving) return;
      const all = ta.value.split(LINE_ENDS), lines = all.filter((l) => l.trim()); if (!lines.length) return;
      setPaste(all.join('\n'));
      const list = state.items;
      state.resolving = lines.length; pasteBtn.disabled = true;
      $('#pasted-cards').textContent = 'Resolving ' + lines.length + ' lines…';
      $('#typed-card').textContent = '';
      const show = (...made) => { const box = $('#pasted-cards'); if (box) box.replaceChildren(...made); };
      try {
        const out = await api('/scan/api/resolve', 'POST', { cards: lines });
        if (state.items !== list) throw new Error('Another list was opened meanwhile, so nothing was added. Press Resolve list again to add the cards to this one.');
        const headings = new Set(out.skipped || []), asked = lines.filter((l, i) => !headings.has(i));
        if (!asked.length) { show(h('div', { class: 'notice warn', text: 'These lines are headings, not cards, so nothing was added.' })); throw null; }
        const doubt = new Set(out.needs_review || []), review = [];
        headings.forEach((i) => dropLine(lines[i]));
        out.cards.forEach((r, i) => { if (!r.card || doubt.has(i)) review.push([r, asked[i]]); else { addItem(r); dropLine(asked[i]); } });
        const added = out.cards.length - review.length, deferred = out.deferred || 0;
        show(h('div', { class: 'notice ' + (deferred ? 'warn' : 'ok'), text: 'Added ' + added + ' line' + (added === 1 ? '' : 's') + ' to the list.' + (review.length ? ' ' + review.length + (review.length === 1 ? ' needs' : ' need') + ' a decision and ' + (review.length === 1 ? 'stays' : 'stay') + ' in the field below:' : '') + (deferred ? ' ' + out.message : '') }),
          ...review.map(([r, typed]) => openLine(r, typed)));
      } catch (err) { if (err) show('Resolve failed: ' + why(err)); }
      state.resolving = 0;
      const again = $('.resolve-list'); if (again) again.disabled = false;
    } }, 'Resolve list');
    pasteBtn.classList.add('primary');
    panel.append(h('div', { class: 'card' }, h('div', { class: 'field' }, h('label', { for: 'type-input', text: 'Type a card name' }), input),
      h('div', { class: 'muted', text: 'Suggestions appear as you type; Enter looks the name up.' })),
      h('div', { id: 'type-result' }, h('div', { id: 'typed-card' }), h('div', { id: 'pasted-cards', text: state.resolving ? 'Resolving ' + state.resolving + ' lines…' : null })),
      h('div', { class: 'card' }, h('div', { class: 'field' }, h('label', { for: 'paste-input', text: 'Paste a deck list' }), ta), pasteBtn));
    window.MtgSuggest.attach(input);
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.defaultPrevented) { e.preventDefault(); lookup(input.value); } });
  }
  function showTypeResult(res) {
    const box = $('#typed-card'); if (!box) return;
    box.textContent = '';
    box.append(resultCard(res, { onAdd: (q) => { addItem(decided(res), q); box.textContent = ''; box.append(addedNote(q, res)); const i = $('#type-input'); if (i) { i.value = ''; i.dispatchEvent(new Event('input', { bubbles: true })); i.focus(); } },
      onOther: () => { const i = $('#type-input'); if (i) i.focus(); },
      redraw: () => showTypeResult(res) }));
  }

  const Menu = window.MtgMenu;
  function kebab(name) { return Menu.kebab('Menu for ' + name); }
  function bindRows(ul, itemOf, open) { Menu.bind(ul, { itemOf, button: '.kebab', skip: 'button,input,a', open: (li, x, y, how) => open(li, x, y, how === 'button') }); }
  const told = (text, actions) => Menu.toast(text, { ok: true, actions: actions || [], ms: actions && actions.length ? 15000 : undefined });
  const scryfallLink = (it) => (it.card && it.card.scryfall_uri) || ('https://scryfall.com/search?q=' + encodeURIComponent('!"' + (it.name || '') + '"'));

  function renderList(panel) {
    const name = h('input', { type: 'text', id: 'session-name', maxlength: '80', placeholder: 'Name this scan (e.g. Trade binder, Aesi upgrades)', value: state.sessionName,
      oninput: (e) => { state.sessionName = e.target.value; state.dirty = true; saveDraft(); } });
    const ul = h('ul', { class: 'ui-lines items', id: 'items' });
    const summary = h('p', { class: 'muted summary', id: 'summary' });
    const msg = h('div', { id: 'list-msg' });
    const changed = () => { state.dirty = true; saveDraft(); draw(); renderBadge(); };
    const remove = (it) => {
      const list = state.items, i = list.indexOf(it); if (i < 0) return;
      list.splice(i, 1); changed();
      const undo = h('button', { type: 'button', class: 'btn small', onclick: () => {
        undo.disabled = true;
        if (state.items !== list) { Menu.toast('Another list is open now, so ' + (oneName(it.name) || 'the card') + ' was not put back.', { error: true }); return; }
        if (state.items.indexOf(it) >= 0) return;
        state.items.splice(Math.min(i, state.items.length), 0, it); changed();
        told((oneName(it.name) || 'The card') + ' is back in the list.');
      } }, 'Undo');
      told('Removed ' + (oneName(it.name) || '?') + '.', [undo]);
    };
    const nearRow = (i) => {
      const k = ul.querySelectorAll('li[data-index] .kebab'), el = k[Math.min(i, k.length - 1)] || save;
      if (el) { el.focus({ preventScroll: true }); reveal(el); }
    };
    const rowMenu = (li, x, y) => {
      const it = state.items[Number(li.dataset.index)]; if (!it) return;
      const name = it.name || '?', CM = window.MtgCardMenu;
      const n = h('output', { text: String(it.quantity) });
      const step = (d) => { it.quantity = Math.max(1, Math.min(999, it.quantity + d)); n.textContent = String(it.quantity); changed(); };
      const back = live(() => rowDots(it));
      Menu.open({ head: oneName(name), label: 'Card: ' + oneName(name), cls: 'scan-menu', focusBack: back, items: [
        Menu.link('Open card', 'eye', '/cards?q=' + encodeURIComponent(name)),
        Menu.link('Add to deck…', 'plus', '/cards?q=' + encodeURIComponent(name)),
        Menu.item('Add to binder', 'collection', () => Menu.collect(name)),
        document.body.hasAttribute('data-watchlist') ? Menu.item('Watch this card', 'bookmark', () => { CM.watch({ name }, { was: false }).catch(() => {}); }) : null,
        it.card ? Menu.item('Printings…', 'image', () => openPicker(it, null, back)) : null,
        h('div', { class: 'qty' }, h('span', { text: 'Copies' }), stepper(() => step(-1), n, () => step(1), true)),
        Menu.item('Copy name', 'copy', () => Menu.copyAndSay(name, 'Name copied.'), { focusBack: true }),
        Menu.link('Open on Scryfall', 'external', scryfallLink(it), { ext: true }),
        Menu.sep(),
        Menu.item('Remove', 'x', () => { const i = state.items.indexOf(it); remove(it); nearRow(i); }, { danger: true })
      ] }, x, y);
    };
    bindRows(ul, (t) => (t && t.closest ? t.closest('ul.items > li[data-index]') : null), rowMenu);
    const draw = () => {
      drawSummary();
      ul.textContent = '';
      state.items.forEach((it, idx) => {
        const card = it.card || {};
        const li = h('li', { 'data-index': String(idx), 'data-name': it.name || '' },
          card.image_small ? h('img', { src: card.image_small, alt: '' }) : h('span', { class: 'thumb' }),
          h('div', { class: 'name' }, h('span', { text: oneName(it.name) || '?' }),
            h('small', null, h('span', { class: 'tone-' + tone(it.status), text: statusLabel(it) }),
              card.set ? h('button', { type: 'button', class: 'secondary setbtn', 'aria-label': 'Printings of ' + (oneName(it.name) || 'card') + ', now ' + printingOf(it),
                onclick: () => openPicker(it) },
                h('span', { class: 'ui-tag setcode', text: printingOf(it) }), icon('chev')) : '',
              finishOf(it) !== 'nonfoil' ? h('span', { class: 'ui-tag foil', text: FINISH_LABEL[finishOf(it)] }) : '')),
          stepper(() => { it.quantity -= 1; if (it.quantity <= 0) state.items.splice(idx, 1); changed(); },
            h('input', { type: 'number', min: '1', max: '999', value: String(it.quantity), 'aria-label': 'Copies of ' + (oneName(it.name) || 'card'),
              onchange: (e) => { const v = copiesIn(e.target); if (!v) { e.target.value = String(it.quantity); Menu.toast(COPIES_RULE, { error: true }); return; } it.quantity = v; changed(); } }),
            () => { it.quantity = Math.min(999, it.quantity + 1); changed(); }),
          kebab(oneName(it.name) || 'card'));
        ul.append(li);
      });
    };
    drawSummary = () => {
      const unmatched = state.items.filter((it) => !it.card).length, total = totalCards();
      const different = new Set(state.items.map((it, i) => ((it.card && it.card.name) || it.name || '#' + i).toLowerCase())).size;
      const saved = state.sessionId ? ' · saved' + (state.sessionName ? ' as ' + state.sessionName : '') + (state.dirty ? ' (unsaved changes)' : '') : ' · not saved yet';
      const worth = worthText();
      summary.textContent = state.items.length ? text.plural(total, 'card') + (different !== total ? ', ' + different + ' different' : '') + (unmatched ? ', ' + unmatched + ' not matched' : '') + (worth ? ' · ' + worth : '') + saved : 'Nothing scanned yet.';
    };
    draw();
    const save = h('button', { id: 'save-btn', class: 'primary', onclick: async () => {
      msg.textContent = '';
      if (!state.items.length) { msg.append(h('div', { class: 'notice error', text: 'Scan or type at least one card first.' })); return; }
      try {
        const out = await saveScan();
        if (name.value !== state.sessionName) name.value = state.sessionName;
        msg.textContent = '';
        msg.append(h('div', { class: 'notice ok' }, out.apart ? 'The saved scan was changed in another place since you opened it. That one is kept, and this list is a scan of its own now. ' : '', 'Saved as ', h('strong', { text: out.name }), '.',
          ...(cfg.assistant ? [' In Claude or ChatGPT, say: “get my scan session ', h('em', { text: out.name }), '” to use these cards.'] : [])));
        buzz(30);
      } catch (err) { msg.textContent = ''; msg.append(h('div', { class: 'notice error', text: err && err.lost ? notKnown('the scan was saved', 'Save scan', err) : 'Save failed: ' + why(err) })); }
    } }, 'Save scan');
    save.classList.add('primary');
    save.title = 'Keep this list on the gateway; your assistant can pick it up with “get my scan session”.';
    const copy = h('button', { class: 'secondary', onclick: async () => {
      const text = state.items.map((it) => it.quantity + ' ' + (it.name || '?') + (it.card && it.card.set ? ' (' + it.card.set.toUpperCase() + ') ' + it.card.collector_number : '') + ({ foil: ' *F*', etched: ' *E*' }[finishOf(it)] || '')).join('\n');
      try { await navigator.clipboard.writeText(text); msg.textContent = ''; msg.append(h('div', { class: 'notice ok', text: 'Deck list copied.' })); }
      catch (e) { msg.textContent = ''; msg.append(h('pre', { text: text })); }
    } }, 'Copy deck list');
    const clear = h('button', { class: 'btn-outline-danger', onclick: () => {
      if (!state.items.length && !state.sessionId) return;
      askConfirm(clear, 'Start a new, empty scan?', 'The saved session (if any) stays on the gateway.', 'Start new scan', () => {
        fillList(null); saveDraft(); name.value = ''; draw(); renderBadge(); msg.textContent = '';
      });
    } }, 'New scan');
    const actions = h('div', { class: 'list-actions' }, save, copy, clear);
    const tools = h('div', { class: 'list-tools' }, summary, sizeSwitch());
    panel.append(h('div', { class: 'card' }, h('div', { class: 'field' }, h('label', { for: 'session-name', text: 'Scan name' }), name), tools, ul, actions), msg);
    if (state.items.length) panel.append(whatNext(msg));
  }

  let saving = null, opening = null, drawSummary = () => {};
  const deletes = new Map();
  function forgetSaved() { newScan(); state.sessionId = null; state.newId = null; state.rev = null; state.sends = []; state.dirty = true; saveDraft(); }
  const listText = (name, items) => name + '\n' + itemsText(items);
  const scanText = () => listText(state.sessionName, state.items);
  function sendScan() {
    const scan = state.scan, name = state.sessionName, sent = scanText();
    const payload = { name, items: state.items }, known = state.sessionId;
    const checked = { save: randomId(), sends: state.sends };
    state.sends = state.sends.concat(checked.save).slice(-8); saveDraft();
    const post = () => {
      if (state.scan === scan && !state.newId) { state.newId = 'scan_' + randomId(); saveDraft(); }
      return api('/scan/api/sessions', 'POST', Object.assign({ id: (state.scan === scan && state.newId) || undefined }, checked, payload));
    };
    const create = () => post().catch(async (err) => {
      if (err.kind !== 'changed' || state.scan !== scan) throw err;
      state.newId = null;
      return Object.assign({}, await post(), { apart: true });
    });
    const run = { scan, sent };
    run.done = (known ? api('/scan/api/sessions/' + encodeURIComponent(known), 'PUT', Object.assign({ rev: state.rev || undefined }, checked, payload))
      .catch(async (err) => {
        const apart = err.kind === 'changed';
        if (!apart && err.kind !== 'not_found' || state.scan !== scan || await deletes.get(known)) throw err;
        const made = await create();
        return Object.assign({}, made, { apart: apart || !!made.apart });
      }) : create()).then(async (out) => {
      const gone = deletes.has(out.id) && await deletes.get(out.id);
      if (state.scan !== scan) return out;
      if (gone) { forgetSaved(); drawSummary(); return out; }
      const untouched = opening && opening.text === scanText();
      state.dirty = scanText() !== sent;
      state.sessionId = out.id; state.newId = null; state.rev = out.rev || null; state.sends = [];
      if (state.sessionName === name) state.sessionName = out.name;
      if (untouched) opening.text = scanText();
      saveDraft(); drawSummary();
      return out;
    }).finally(() => { if (saving === run) saving = null; });
    saving = run;
    return run.done;
  }
  let marking = Promise.resolve(), marked = 0;
  const inTime = (work) => Promise.race([work, sleep(5000).then(() => { throw new Error('the gateway is still noting what is in your binder. Try again in a moment.'); })]);
  function keepMarks(begun, undone) {
    marked += 1;
    marking = marking.then(() => sendMarks(begun, undone)).catch(() => {});
  }
  async function sendMarks(begun, undone) {
    while (saving && saving.scan === begun.scan) await saving.done.catch(() => {});
    const id = (state.scan === begun.scan && state.sessionId) || begun.id;
    if (!id) return;
    for (let tries = 0; tries < 3; tries += 1) {
      try {
        const kept = await api('/scan/api/sessions/' + encodeURIComponent(id)), save = randomId();
        if (!shareMarks(kept.items || [], begun, undone)) return;
        const here = state.sessionId === id && state.rev === kept.rev;
        if (here) { state.sends = state.sends.concat(save).slice(-8); saveDraft(); }
        const out = await api('/scan/api/sessions/' + encodeURIComponent(id), 'PUT', { name: kept.name, items: kept.items, rev: kept.rev || undefined, save });
        if (here && state.sessionId === id && state.rev === kept.rev) { state.rev = out.rev || null; saveDraft(); }
        return;
      } catch (err) { if (!err || err.kind !== 'changed') return; }
    }
  }
  async function dropSaved(id, body) {
    const path = '/scan/api/sessions/' + encodeURIComponent(id);
    try { await api(path, 'DELETE', body); return true; }
    catch (err) { if (!err.lost) return err.kind === 'not_found'; }
    try { await api(path); return false; } catch (err) { return err.kind === 'not_found' || null; }
  }
  async function saveScan() {
    const scan = state.scan;
    while (saving && saving.scan === scan) {
      const out = await saving.done;
      if (state.scan !== scan || !state.dirty) return out;
    }
    return sendScan();
  }
  async function ensureSaved() {
    const scan = state.scan;
    if (state.sessionId && !state.dirty) {
      try {
        const now = await api('/scan/api/sessions/' + encodeURIComponent(state.sessionId));
        if (!state.rev || now.rev === state.rev) return now.id;
      }
      catch (err) { if (err.kind !== 'not_found') throw err; }
    }
    let out = await saveScan();
    while (state.scan === scan && state.dirty) out = await saveScan();
    return state.scan === scan ? out.id : null;
  }
  const lostWhy = (err) => (err.lost && err.message !== 'no answer' ? 'The connection was lost before the gateway answered' : 'The gateway gave no clear answer') + ', so it is not known whether ';
  const notKnown = (what, press, err) => lostWhy(err) + what
    + '. Press ' + press + ' again: nothing is done twice.';
  function whatNext(msg) {
    const note = (kind, text) => { msg.textContent = ''; msg.append(h('div', { class: 'notice ' + kind, text: text })); };
    const toCollection = h('button', { class: 'secondary', onclick: async () => {
      const scan = state.scan, matched = state.items.filter((it) => it.card), whole = matched.length === state.items.length;
      if (!matched.length) { note('error', 'No card is matched yet; fix the ones not matched first.'); return; }
      const toSend = matched.map((it) => [it, it.quantity - inBinder(it)]).filter(([, n]) => n > 0), resolved = toSend.map(([it]) => it);
      if (!resolved.length) { note('ok', 'This list was saved to your binder already, so nothing was added.'
        + ' To add more copies, scan them again or raise their number.'); return; }
      const keys = resolved.map(lineKey), mark1 = (r, by) => { const it = resolved[r.index]; if (it) markSent(it, keys[r.index], by * Math.min(r.added_quantity || 0, by > 0 && onWay.has(it) ? onWay.get(it).n : Infinity)); };
      const begun = { scan, id: state.sessionId, items: state.items, rows: state.items.slice(), keys };
      const learn = (undone) => { if (state.scan !== scan && begun.id && state.sessionId === begun.id) shareMarks(state.items, begun, undone); };
      toCollection.disabled = true;
      let sent = null, again = false;
      try {
        note('', 'Saving ' + plural(resolved.length, 'card') + ' to your binder…');
        const now = { items: toSend.map(([it, n]) => ({ card: it.card, quantity: n, finish: finishOf(it) })), source: 'scan' };
        const before = sentToBinder(), mark = listMark(now.items);
        again = !!before; sent = before || { number: window.MtgFetch.saveId(), at: Date.now(), mark };
        if (sent.mark !== mark) {
          endBinderSave(scan, sent);
          note('error', 'The list has changed since a save whose answer was lost. Look in your binder for what was saved, then press Save to binder again.');
          toCollection.disabled = false;
          return;
        }
        sent.again = again; binderSent.set(scan, sent); saveDraft();
        const listed = JSON.stringify(state.items), before1 = itemsText(state.items), name = state.sessionName;
        toSend.forEach(([it, n]) => onWay.set(it, { key: lineKey(it), n }));
        const out = await sendNumbered('/collection/api/add', 'POST', now, sent);
        endBinderSave(scan, sent);
        const added = out.added || [];
        added.forEach((r) => mark1(r, 1)); learn();
        const n = added.reduce((a, r) => a + (r.added_quantity != null ? r.added_quantity : (r.quantity || 0)), 0);
        msg.textContent = '';
        const rows = added.filter((r) => r && r.id != null);
        const copiesOf = (r) => r.added_quantity != null ? r.added_quantity : (r.quantity || 0);
        const all = whole && !(out.skipped || []).length;
        let taken = 0, ended = null, after = scan, unknown = false;
        if (state.scan === scan && all && state.sessionId) {
          const id = state.sessionId, gone = dropSaved(id, { rev: state.rev || undefined, sends: state.sends });
          deletes.set(id, gone);
          unknown = await gone === null;
          if (await gone !== false) { ended = { id, name, items: JSON.parse(listed) }; if (state.scan === scan) { after = state.scan = {}; state.sessionId = null; state.newId = null; state.rev = null; state.sends = []; } }
        }
        if (state.scan === after && all && !state.sessionId) state.dirty = itemsText(state.items) !== before1;
        saveDraft(); drawSummary();
        if (state.scan === scan || state.scan !== after) keepMarks(begun);
        const putBack = async () => {
          if (ended) {
            const back = await api('/scan/api/sessions', 'POST', ended).catch((err) => {
              if (err.kind === 'changed') return null;
              if (state.scan === after && !state.sessionId) { state.dirty = state.items.length > 0; saveDraft(); drawSummary(); }
              throw err;
            });
            deletes.delete(ended.id); ended = null;
            if (!back) state.dirty = state.items.length > 0;
            else if (state.scan === after && !state.sessionId) { state.sessionId = back.id; state.rev = back.rev || null; state.sessionName = state.sessionName || back.name; state.dirty = scanText() !== listText(back.name, JSON.parse(listed)); }
          } else if (state.scan === after && !state.sessionId) state.dirty = state.items.length > 0;
          saveDraft(); drawSummary();
        };
        const undo = rows.length ? h('button', { type: 'button', class: 'btn small', onclick: async () => {
          undo.disabled = true;
          try {
            while (rows.length) {
              const r = rows[0], sent = r.sent || { number: window.MtgFetch.saveId(), at: Date.now() };
              sent.again = !!r.sent; r.sent = sent;
              const q = r.name ? '?name=' + encodeURIComponent(r.name) : '';
              if (r.went_to === 'new') await sendNumbered('/collection/api/rows/' + encodeURIComponent(r.id) + q, 'DELETE', undefined, sent);
              else await sendNumbered('/collection/api/rows/' + encodeURIComponent(r.id), 'POST', { delta: -(r.added_quantity || 0), name: r.name || undefined }, sent);
              taken += copiesOf(r);
              mark1(r, -1); learn(true);
              rows.shift(); saveDraft();
            }
            const kept = !!ended;
            await putBack();
            if (!kept) keepMarks(begun, true);
            note('ok', 'Taken out of your binder again.' + (kept ? ' The saved scan is back too.' : ''));
          } catch (err) {
            undo.disabled = false;
            if (rows.length && err && err.answered && !err.unsure) delete rows[0].sent;
            msg.textContent = '';
            const said = !rows.length ? 'Taken out of your binder again, but the saved scan is not back yet: ' + why(err) + ' Press Undo again. '
              : err && err.lost ? (taken ? 'Took ' + taken + ' of ' + n + ' copies out of your binder. ' : '') + notKnown('the next card was taken out of your binder', 'Undo', err) + ' '
              : taken ? 'Took ' + taken + ' of ' + n + ' copies out of your binder; the rest could not be taken out: ' + why(err) + ' Press Undo again for the rest. '
              : (err && err.unsure ? '' : 'Could not undo: ') + why(err) + ' ';
            msg.append(h('div', { class: 'notice error' }, said, undo));
          }
        } }, 'Undo') : null;
        msg.append(h('div', { class: 'notice ok' }, 'Saved ' + plural(added.length, 'card') + ' (' + n + (n === 1 ? ' copy' : ' copies') + ') to your binder. ', h('a', { href: '/collection' }, 'Open the binder'),
          (out.skipped || []).length || !whole ? ' Cards Archidekt could not match were left out.' : '', state.scan === scan && state.sessionId ? ' The saved scan was kept.' : unknown ? ' It is not known whether the saved scan was deleted; Sessions shows it if not.' : '', out.finish_note ? ' ' + out.finish_note : '', ...(undo ? [' ', undo] : [])));
        buzz(30);
      } catch (err) {
        const unknown = !!err && (err.lost || (sent && sent.again && !err.answered));
        if (sent && !unknown) { ((err && err.added) || []).forEach((r) => mark1(r, 1)); learn(); if (err && err.added && err.added.length) keepMarks(begun); endBinderSave(scan, sent); }
        note('error', unknown ? notKnown('the cards were added to your binder', 'Save to binder', err) : err && err.unsure ? why(err) : 'Could not add to the binder: ' + why(err));
      }
      resolved.forEach((it) => onWay.delete(it));
      toCollection.disabled = false;
    } }, 'Save to binder');
    const deckSel = h('select', { id: 'deck-pick', 'aria-label': 'Deck to add the cards to' }, h('option', { value: '', text: 'Loading your decks…' }));
    const toDeck = h('button', { class: 'secondary', disabled: true, onclick: async () => {
      if (!deckSel.value) { note('error', 'Pick a deck first.'); return; }
      try { const id = await ensureSaved(); if (id) location.href = '/decks/' + encodeURIComponent(deckSel.value) + '?scan_session=' + encodeURIComponent(id); }
      catch (err) { note('error', err && err.lost ? notKnown('the scan was saved', 'Add to deck', err) : 'Could not save the scan: ' + why(err)); }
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
      try { const id = await ensureSaved(); if (id) location.href = '/decks/new?scan_session=' + encodeURIComponent(id); }
      catch (err) { note('error', err && err.lost ? notKnown('the scan was saved', 'New deck from these cards', err) : 'Could not save the scan: ' + why(err)); }
    } }, 'New deck from these cards');
    return h('section', { class: 'card next', 'aria-label': 'What next' },
      h('h2', { text: 'What next?' }),
      h('div', { class: 'nextrow' }, h('div', { class: 'what' }, h('strong', { text: 'Keep them as owned cards' }), h('small', { class: 'muted', text: 'Adds the matched cards to your binder; the scan is then done with.' })), toCollection),
      h('div', { class: 'nextrow' }, h('div', { class: 'what' }, h('strong', { text: 'Add them to one of your decks' }), h('small', { class: 'muted', text: 'Opens the deck with these cards ready to review: pick their categories, then add them.' }), deckSel), toDeck),
      h('div', { class: 'nextrow' }, h('div', { class: 'what' }, h('strong', { text: 'Start a new deck' }), h('small', { class: 'muted', text: 'Opens the new-deck form with this list as the deck list.' })), newDeck));
  }

  function freeHeight(node) { node.style.minHeight = ''; }

  async function renderSessions(panel) {
    const { backTo, backFrom } = state;
    state.backTo = state.backFrom = null;
    panel.append(h('p', { class: 'muted', text: 'Loading…' }));
    try {
      const out = await api('/scan/api/sessions');
      if (state.tab !== 'sessions') return;
      const stayed = !backFrom || !leftPlace(backFrom);
      panel.textContent = '';
      if (!out.sessions.length) { freeHeight(panel); panel.append(h('div', { class: 'card', text: 'No saved scans yet.' })); return; }
      const ul = h('ul', { class: 'ui-lines sessions items' });
      const byId = {};
      const load = (full) => { deletes.delete(full.id); fillList({ items: full.items, sessionId: full.id, sessionName: full.name, rev: full.rev }); saveDraft(); renderBadge(); showTab('list'); };
      const failed = (text, err, unknown) => {
        if (state.tab !== 'sessions') return;
        const old = panel.querySelector(':scope > .notice.error');
        if (old) old.remove();
        panel.prepend(h('div', { class: 'notice error', role: 'alert', text: err && err.lost && unknown ? lostWhy(err) + unknown + '.' : text + ': ' + why(err) }));
      };
      const askOpen = (s, anchor, then) => askConfirm(anchor, 'Open “' + s.name + '”?', (state.sessionId ? 'The changes to ' + (state.sessionName ? '“' + state.sessionName + '”' : 'this scan') + ' are not saved.' : 'Your list of ' + plural(totalCards(), 'card') + ' is not saved.')
        + ' Opening this scan takes the list’s place, and there is no undo. To keep it, press Cancel, then Save scan in the List tab.', 'Open without saving', then);
      const openSaved = (s, anchor) => {
        if (unsaved(state) && !(saving && saving.scan === state.scan && saving.sent === scanText())) askOpen(s, anchor, () => open(s, anchor, true));
        else open(s, anchor, false);
      };
      const open = async (s, anchor, sure) => {
        const mine = opening = { text: scanText() }, scan = state.scan;
        let full;
        try { for (let was = -1; was !== marked;) { await inTime(marking); was = marked; full = await api('/scan/api/sessions/' + encodeURIComponent(s.id)); } }
        catch (err) { if (opening === mine) failed('Could not open “' + s.name + '”', err); return; }
        if (!sure && saving && saving.scan === scan) await saving.done.catch(() => {});
        if (opening !== mine || state.scan !== scan || scanText() !== mine.text) return;
        if (sure || !unsaved(state)) load(full); else if (state.tab === 'sessions') askOpen(s, anchor, () => load(full));
      };
      const del = (s, anchor) => askConfirm(anchor, 'Delete “' + s.name + '”?', 'This deletes the scan from the gateway. There is no undo.', 'Delete', async () => {
        const from = placeNow(), asked = api('/scan/api/sessions/' + encodeURIComponent(s.id), 'DELETE', {});
        const ids = out.sessions.map((x) => x.id), i = ids.indexOf(s.id);
        deletes.set(s.id, asked.then(() => true, (err) => err.kind === 'not_found'));
        try { await asked; } catch (err) { if (err.kind !== 'not_found') { if (err.lost && state.sessionId === s.id) { state.dirty = true; saveDraft(); } failed('Could not delete “' + s.name + '”', err, '“' + s.name + '” was deleted. Open Sessions again to see'); return; } }
        if (state.sessionId === s.id || state.newId === s.id) forgetSaved();
        if (state.tab === 'sessions') { state.backTo = ids[i + 1] || ids[i - 1] || null; state.backFrom = from; showTab('sessions'); }
      });
      const rename = (s, opener) => {
        const B = window.MtgBox, input = h('input', { type: 'text', id: 'rename-input', maxlength: '80', value: s.name });
        let sending = false;
        const wait = (on) => { sending = on; if (B.current() === box) box.busy(on); };
        const send = async () => {
          if (sending) return;
          const name = input.value.trim(); if (!name) { box.fieldError(input, 'Give the scan a name.'); return; }
          const from = placeNow();
          wait(true); box.note('');
          try {
            const out = await api('/scan/api/sessions/' + encodeURIComponent(s.id), 'PUT', { name });
            if (state.sessionId === s.id) { state.sessionName = out.name; saveDraft(); }
          } catch (err) {
            wait(false);
            if (B.current() !== box) { failed('Could not rename “' + s.name + '”', err, '“' + s.name + '” was renamed. Open Sessions again to see'); return; }
            box.note(err && err.lost ? notKnown('the scan was renamed', 'Rename', err) : 'Could not rename the scan: ' + why(err), true); return;
          }
          if (B.current() === box) box.close();
          if (state.tab === 'sessions') { state.backTo = s.id; state.backFrom = from; showTab('sessions'); }
        };
        input.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); send(); } });
        const box = B.open({ title: 'Rename scan', body: h('div', { class: 'field' }, h('label', { for: 'rename-input', text: 'New name' }), input),
          actions: [B.button('Cancel', 'btn', null, { cancel: true }), B.button('Rename', 'primary', send)], returnFocus: opener });
        input.select();
      };
      const inRow = (s, part) => live(() => document.querySelector('ul.sessions > li[data-id="' + s.id + '"] ' + part));
      const rowMenu = (li, x, y) => {
        const s = byId[li.dataset.id]; if (!s) return;
        const dots = inRow(s, '.kebab');
        Menu.open({ head: s.name, label: 'Scan: ' + s.name, cls: 'scan-menu', focusBack: dots, items: [
          Menu.item('Open', 'eye', () => openSaved(s, dots)),
          Menu.item('Rename…', 'edit', () => rename(s, dots)),
          Menu.sep(),
          Menu.item('Delete…', 'trash', () => del(s, dots), { danger: true })
        ] }, x, y);
      };
      bindRows(ul, (t) => (t && t.closest ? t.closest('ul.sessions > li[data-id]') : null), rowMenu);
      out.sessions.forEach((s) => {
        byId[s.id] = s;
        const li = h('li', { 'data-id': s.id },
          h('a', { href: '#', onclick: (e) => { e.preventDefault(); openSaved(s, inRow(s, 'a')); } },
            h('strong', { text: s.name, title: s.name }), h('small', { style: 'display:block', class: 'muted', text: text.plural(s.card_count, 'card') + ' · ' + s.status + (s.unresolved ? ' · ' + s.unresolved + ' not matched' : '') + ' · ' + text.when(s.updated_at * 1000) })),
          h('button', { type: 'button', class: 'btn-outline-danger icon-only', 'aria-label': 'Delete ' + s.name, title: 'Delete', onclick: () => del(s, inRow(s, '.btn-outline-danger')) }, icon('trash')),
          kebab(s.name));
        ul.append(li);
      });
      panel.append(h('div', { class: 'card' }, ul));
      const again = backTo && ul.querySelector('li[data-id="' + CSS.escape(backTo) + '"] .kebab');
      freeHeight(panel);
      if (again && unfocused()) { again.focus({ preventScroll: true }); if (stayed) reveal(again); }
      const asked = ASK_DELETE && byId[ASK_DELETE] && ul.querySelector('li[data-id="' + CSS.escape(ASK_DELETE) + '"] .btn-outline-danger');
      if (asked && !state.askedDelete) { state.askedDelete = true; del(byId[ASK_DELETE], asked); }
    } catch (err) {
      if (state.tab !== 'sessions') return;
      freeHeight(panel); panel.textContent = ''; panel.append(h('div', { class: 'notice error', text: 'Could not load sessions: ' + why(err) }));
    }
  }

  function install() {
    if (state.installPrompt) { state.installPrompt.prompt(); state.installPrompt = null; const b = $('#install-btn'); if (b) b.classList.remove('show'); }
  }
  window.addEventListener('beforeinstallprompt', (e) => { e.preventDefault(); state.installPrompt = e; const b = $('#install-btn'); if (b) b.classList.add('show'); });
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/scan/sw.js?v=' + encodeURIComponent(cfg.version), { scope: '/scan' }).catch(() => {});
  window.addEventListener('pagehide', stopCamera);
  document.addEventListener('visibilitychange', () => { if (document.hidden) stopCamera(); else if (state.tab === 'camera') { const v = root.querySelector('video'); if (v && !state.stream) startCamera(v); } });

  window.addEventListener('storage', (e) => { if (tabId && e.key === draftKey(tabId) && takenOver(e.newValue)) leaveToOtherTab(true); });
  window.addEventListener('storage', (e) => { if (window.__scan && $('#other-lists') && (e.key === DRAFT_KEY || String(e.key).startsWith(LIST_KEY))) offerOtherLists(); });
  window.addEventListener('pageshow', (e) => {
    if (!e.persisted || !tabId) return;
    let now = null;
    try { now = localStorage.getItem(draftKey(tabId)); } catch (err) {  }
    if (now !== kept) location.reload(); else takeTab(tabId);
  });

  const shared = { state, cleanOcr, preprocess, addItem, scanRegion, showTab, api,
    parseInfoLine, cardRequest, infoRegionOf, setSetLock, getSetLock, setFoilDefault, getFoilDefault,
    flattenCard, flatTitleRegion, flatInfoRegion, glareOf, torchSupported, setTorch, getTorch, cameraRanges, setCamera,
    tierOf, handleContinuous, undoLastAdd, startContinuous, stopContinuous, noCardFrame, noOutlineFrame, nameIsComplete, ensureOcr,
    scanFile, guideTitleRegion, listValue, sharpnessOf, photoCanvas,
    loadPrints, choosePrinting, setFoil, foilChoices, openPicker, closePicker,
    ownCamera: PICTURES, identifyPicture, pictureResult, pickPrinting, watchFrame, clampArea, editArea, showMiss, addPicture, changeAdded, undoAdded, openSettings, closeSettings };

  const begin = () => { window.__scan = shared; loadDeviceChoices(); render(); offerOtherLists(); noteUnkept(); readPrices(); };
  const loaded = loadDraft();
  if (loaded) loaded.then(begin); else begin();
})();
