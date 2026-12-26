'use strict';
/* Derby Deck, the shared part. The desktop table (index.html) loads this file first and the phone page will too, so
   both show the same horse pictures, the same picture locks, the same covered results and the same card numbers.
   Nothing in here draws a screen. The page on top sets KEY (this launch's key: the server writes it into the page,
   never into this file) and fills in UI below.
   Everything the site sent (names, tracks, conditions, messages) goes through esc() before it enters HTML. */

// What the page on top supplies. Each page sets its own.
const UI = {
  login(msg) {},              // the site wants a log-in: show the log-in box
  seen() {},                  // a result was just uncovered: redraw whatever lists results
  want() { return null; },    // the next horse whose card row should be read, or null. Sets S.cardSlow when nothing on screen is waiting.
  card(id) {},                // a card row arrived for this horse: redraw it wherever it shows
};

const T0 = performance.now();
const BC = window.__bc = { t: {} };                       // timings, read by the tests
const S = { place: 'table', status: null, horses: null, hErr: null, results: null, rErr: null, entries: null, pending: null,
            cards: {}, pages: {}, rfs: {}, charts: {}, stand: null, mat: null, lift: null, played: {}, trackPage: 0,
            rackOrder: 'need', rackF: { age: '', sex: '', cond: '', coat: '', surf: '', kind: '', lists: [] }, res: { cur: null, flipped: false, skipped: {}, watched: {} } };

// ---------- helpers
const esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const clamp = (lo, v, hi) => Math.max(lo, Math.min(hi, v));
const num = v => /^\d+(\.\d+)?$/.test(String(v == null ? '' : v).trim()) ? parseFloat(v) : null;
const int = v => { const n = parseInt(String(v == null ? '' : v).replace(/,/g, ''), 10); return isNaN(n) ? null : n; };
const money = v => '$' + Number(v).toLocaleString('en-US');
const kmoney = v => { v = Number(v) || 0; return v >= 1e6 ? '$' + (v / 1e6).toFixed(v >= 1e7 ? 0 : 1) + 'm' : v >= 1e4 ? '$' + Math.round(v / 1000) + 'k' : money(v); };
const ord = n => n + (n % 100 >= 11 && n % 100 <= 13 ? 'th' : ({ 1: 'st', 2: 'nd', 3: 'rd' }[n % 10] || 'th'));
const isDate = s => /^\d{4}-\d\d-\d\d/.test(s || '');
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'], DOW = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const shortDate = s => isDate(s) ? MON[+s.slice(5, 7) - 1] + ' ' + s.slice(8, 10) : '';
const dayName = s => { if (!isDate(s)) return ''; const d = new Date(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10)); return DOW[d.getDay()] + ' ' + shortDate(s); };
// Times from the site are the site's clock (US Eastern). A page that sets window.DECK_LOCALTZ = true (the phone) shows
// them in the device's own time zone instead; every rule (what is held, when a race has gone off) stays on the site's clock.
const LOCALTZ = () => typeof window !== 'undefined' && window.DECK_LOCALTZ === true;
function etLocal(s) {                                       // "2026-12-13 19:05" on the site's clock -> that moment as a Date
  const m = /^(\d{4})-(\d\d)-(\d\d)[ T]+(\d\d?):(\d\d)/.exec(String(s || '')); if (!m) return null;
  try {
    const guess = Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]);
    const off = t => { const d = new Date(t); return new Date(d.toLocaleString('en-US', { timeZone: 'UTC' })) - new Date(d.toLocaleString('en-US', { timeZone: 'America/New_York' })); };
    let t = guess + off(guess); t = guess + off(t); return new Date(t);
  } catch (e) { return null; }
}
const tzWord = () => LOCALTZ() ? '' : ' ET';
const hm12 = (h, mm) => ((h + 11) % 12 + 1) + ':' + mm + (h < 12 ? ' am' : ' pm');
const clock = s => {
  if (LOCALTZ()) { const d = etLocal(s); if (d) return hm12(d.getHours(), String(d.getMinutes()).padStart(2, '0')); }
  const m = /(\d\d?):(\d\d)/.exec((s || '').slice(10)); if (!m) return ''; return hm12(+m[1], m[2]);
};
// The day a site time falls on where it is shown: the device's day on the phone, the site's day elsewhere.
const tzDay = s => { const d = LOCALTZ() && etLocal(s); return d ? ymd(d) : String(s || '').slice(0, 10); };
const ymd = d => d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
function etNow() { try { return new Date(new Date().toLocaleString('en-US', { timeZone: 'America/New_York' })); } catch (e) { return new Date(); } }
function toast(msg, ms) { const d = document.createElement('div'); d.className = 'msg'; d.textContent = msg; $('#toast').append(d); setTimeout(() => d.remove(), ms || 6000); }

// localStorage, always inside try/catch, with a copy in memory so the page still works when storage is off
const MEM = {};
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); if (v != null) return JSON.parse(v); } catch (e) {} return k in MEM ? MEM[k] : d; },
  set(k, v) { MEM[k] = v; try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} },
};

let FRONT = 0;                                            // requests the user is waiting on; background card reads step aside for them
async function api(path, body, background) {
  const opt = { headers: { 'X-Barn-Key': KEY } };
  if (body !== undefined) { opt.method = 'POST'; opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
  let r, j = {};
  if (!background) FRONT++;
  try {
    try { r = await fetch(path, opt); } catch (e) { throw new Error('Derby Deck is not running. Start it again.'); }
    try { j = await r.json(); } catch (e) {}
  } finally { if (!background) FRONT--; }
  // older back-end messages may still name the app Derby Deck; show them as Derby Deck
  const own = v => typeof v === 'string' ? v.replace(/\bThe Barn\b/g, 'Derby Deck') : v;
  if (j && typeof j === 'object') { j.error = own(j.error); j.message = own(j.message); }
  if (r.status === 401 && j.login) { UI.login(j.error); throw new Error(j.error || 'Log in first.'); }
  // A hosted copy's front door: after a redeploy this page's sign-in is gone, so go all the way out to its sign-in page
  // (or to choosing a password). The page that loads after signing in is the new one.
  if (r.status === 401 && /Derby Deck (again|password first)/.test(j.error || '')) { location.replace(/password first/.test(j.error) ? '/password' : '/login'); throw new Error(j.error); }
  if (r.status === 403 && typeof HOSTED !== 'undefined' && HOSTED && /out of date/.test(j.error || '')) {      // once a minute at most, so a refusal can never loop
    let t = 0; try { t = +sessionStorage.getItem('bc_reload') || 0; sessionStorage.setItem('bc_reload', String(Date.now())); } catch (e) {}
    if (Date.now() - t > 60000) { location.reload(); throw new Error('This page is out of date. Loading the new one.'); }
  }
  if (r.status === 403) throw new Error('This page is out of date. Close Derby Deck and start it again.');
  if (!r.ok) throw new Error(j.error || ('Error ' + r.status));
  return j;
}

// ---------- drawings (from the concept kit)
const SHOE = `<svg viewBox="0 0 40 40" aria-hidden="true"><path d="M9 34V19a11 11 0 0 1 22 0v15h-6V19a5 5 0 0 0-10 0v15z" fill="#e0bb62" stroke="#5a4310" stroke-width="1.4"/><g fill="#5a4310"><circle cx="12" cy="29" r="1.1"/><circle cx="12" cy="22" r="1.1"/><circle cx="15" cy="14.5" r="1.1"/><circle cx="25" cy="14.5" r="1.1"/><circle cx="28" cy="22" r="1.1"/><circle cx="28" cy="29" r="1.1"/></g></svg>`;
const COATS = {
  bay: { b: '#7b4526', s: '#5b3019', h: '#9a5c36', m: '#17110d' }, 'dk bay': { b: '#4a2a1b', s: '#321a10', h: '#63392a', m: '#0e0a08' },
  chestnut: { b: '#a8552a', s: '#84401d', h: '#c8723f', m: '#7b3a1a' }, gray: { b: '#b7bcc5', s: '#8f96a2', h: '#dfe3e9', m: '#727a88' },
  black: { b: '#2a2623', s: '#171412', h: '#45403b', m: '#0a0908' }, roan: { b: '#a27c70', s: '#7d5a50', h: '#c09a8e', m: '#55372f' },
  unknown: { b: '#5d6678', s: '#454d5d', h: '#737d90', m: '#2c323e' },          // coat not read yet: a plain shape, not a guess
};
function coatKey(color) {
  const c = String(color || '').toLowerCase();
  if (!c) return 'unknown';
  if (/dark|dk|brown/.test(c)) return 'dk bay';
  if (/chestnut|sorrel/.test(c)) return 'chestnut';
  if (/gr[ae]y|white/.test(c)) return 'gray';
  if (/black/.test(c)) return 'black';
  if (/roan/.test(c)) return 'roan';
  if (/bay/.test(c)) return 'bay';
  return 'unknown';
}
// Real photos by coat. Each coat has a pool of pictures so the stable does not all look like one horse; a horse always
// gets the same one (picked from its id), so its card does not change between visits. File names: horse-<coat>-NN.jpg.
const PHOTO = { bay: 106, 'dk bay': 105, chestnut: 109, gray: 74, black: 72, roan: 75 };   // full-body pictures, body-<coat>-NN.jpg
const PHOTOFILE = { bay: 'bay', 'dk bay': 'dark-bay', chestnut: 'chestnut', gray: 'grey', black: 'black', roan: 'roan' };
// Picture locks: the picture a horse is first shown with is saved on this PC (pics.json) and kept for good, so adding
// pictures to a coat's pool only changes what new horses get. Horses whose coat was known before the pool grew are
// locked to the picture the old pool sizes gave them (PHOTO_V1), so nobody you know changes look.
const PHOTO_V1 = { bay: 28, 'dk bay': 27, chestnut: 30, gray: 25, black: 28, roan: 29 };
const PICLOCK = {}; let PICNEW = {}, PICT = 0, PICREADY = false;
function picNum(coat, id) {
  if (!/^\d{9,12}$/.test(String(id || ''))) return pickN(id, PHOTO[coat]);   // horse ids only
  const L = PICLOCK[id];
  if (L) { const i = L.lastIndexOf(':'), c = L.slice(0, i), n = +L.slice(i + 1); if (c === coat && n < PHOTO[coat]) return n; }
  const n = pickN(id, PHOTO[coat]);
  if (PICREADY && !L) { PICLOCK[id] = PICNEW[id] = coat + ':' + n; if (!PICT) PICT = setTimeout(savePics, 1500); }
  return n;
}
async function savePics() {
  PICT = 0; const locks = PICNEW; PICNEW = {}; if (!Object.keys(locks).length) return;
  try { await api('/api/pics', { locks }, true); } catch (e) { Object.assign(PICNEW, locks); }
}
async function loadPics() {
  try {
    const d = await api('/api/pics', undefined, true);
    Object.assign(PICLOCK, d.locks || {});
    if (!d.migrated) {                     // once: every horse whose coat is already known keeps the picture it had
      const book = await api('/api/coats?all=1', undefined, true), locks = {};
      for (const [id, color] of Object.entries(book || {})) {
        const k = coatKey(color);
        if (PHOTO_V1[k] && !PICLOCK[id]) locks[id] = PICLOCK[id] = k + ':' + pickN(id, PHOTO_V1[k]);
      }
      await api('/api/pics', { locks, migrated: true }, true);
    }
  } catch (e) { /* no locks: pictures still show, they just are not saved this time */ }
  PICREADY = true;
}
// This page's id for the pings. When the page closes it says goodbye, so on the PC Derby Deck stops a few seconds after
// its last window closes (a reload says goodbye too, but the new page pings straight away under a new id).
const PAGE_ID = Math.random().toString(36).slice(2, 10).padEnd(8, '0');
const ping = () => fetch('/api/ping?p=' + PAGE_ID).catch(() => {});
ping();
addEventListener('pagehide', () => { try { fetch('/api/bye', { method: 'POST', keepalive: true, headers: { 'X-Barn-Key': KEY, 'Content-Type': 'application/json' }, body: JSON.stringify({ p: PAGE_ID }) }); } catch (e) {} });
addEventListener('pagehide', () => { if (Object.keys(PICNEW).length) try { fetch('/api/pics', { method: 'POST', keepalive: true, headers: { 'X-Barn-Key': KEY, 'Content-Type': 'application/json' }, body: JSON.stringify({ locks: PICNEW }) }); } catch (e) {} });
function pickN(id, n) { let x = 5381; for (const c of String(id || '')) x = ((x * 33) ^ c.charCodeAt(0)) >>> 0; return x % n; }
const FIRSTN = 4;   // first-time starter art, first-NN.jpg: a horse that has never run has no page read, so no coat
function horsePic(coat, halter, id) {
  const fh = !PHOTO[coat] && id ? horseById(id) : null;
  if (fh && !int(fh.r)) return `<div class="ph-first"><img src="/static/first-${String(pickN(id, FIRSTN) + 1).padStart(2, '0')}.jpg" alt="" decoding="async"><i class="gloss"></i><span class="fs-tag">FIRST-TIME STARTER</span></div>`;
  if (!PHOTO[coat]) return `<div class="ph-none">${SHOE}<span>coat not read</span></div>`;      // an unread coat is not guessed
  const n = String(picNum(coat, id) + 1).padStart(2, '0');
  return `<img class="ph c-${coat.replace(' ', '')}" src="/static/body-${PHOTOFILE[coat]}-${n}.jpg" alt="" decoding="async">`;
}
function bust(coat, halter) {
  const c = COATS[coat] || COATS.unknown;
  return `<svg class="bust" viewBox="0 0 200 170" aria-hidden="true">
  <path d="M86 26 L84 4 Q95 12 100 30 Z" fill="${c.s}"/>
  <path d="M22 170 C22 118 56 64 98 40 L106 12 Q116 22 116 40 C137 50 160 88 171 116 C178 128 178 143 167 147 C158 150 150 146 146 139 C137 133 129 126 119 124 C109 124 101 118 99 111 C99 132 113 154 130 170 Z" fill="${c.b}"/>
  <path d="M99 111 C99 132 113 154 130 170 L84 170 C84 150 90 128 99 111 Z" fill="${c.s}" opacity=".75"/>
  <path d="M120 44 C138 56 157 88 168 114 C160 96 142 70 124 58 Z" fill="${c.h}" opacity=".8"/>
  <ellipse cx="114" cy="96" rx="15" ry="18" fill="${c.h}" opacity=".35"/>
  <path d="M98 40 C84 46 60 70 44 104 C34 126 26 150 22 170 L40 170 C42 152 46 140 52 128 L48 146 C54 126 60 114 68 102 L64 118 C72 98 80 86 90 74 L86 88 C94 70 100 58 106 46 Z" fill="${c.m}"/>
  <path d="M104 38 C110 44 116 54 116 66 C110 60 104 52 102 42 Z" fill="${c.m}"/>
  <ellipse cx="126" cy="72" rx="5.2" ry="4.2" fill="#0b0806"/><circle cx="127.6" cy="70.6" r="1.3" fill="#fff" opacity=".85"/>
  <ellipse cx="165" cy="131" rx="3.4" ry="4.6" fill="#0b0806" opacity=".85" transform="rotate(-24 165 131)"/>
  <path d="M148 139 Q156 138 162 133" stroke="#0b0806" stroke-width="1.6" fill="none" opacity=".6"/>
  ${halter === false ? '' : `<g fill="none" stroke="#2a1710" stroke-width="4.2" stroke-linecap="round"><path d="M154 100 L139 131"/><path d="M146.5 114 C132 106 118 90 106 46"/><path d="M118 82 C112 96 106 106 100 112"/></g><circle cx="146.5" cy="115" r="4.6" fill="none" stroke="#e0bb62" stroke-width="2.4"/>`}
  </svg>`;
}
const ICON = {
  sharp: `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M9.5 1 3 9h4l-1 6 7-8.5H8.6z" fill="#8a6500"/></svg>`,
  ready: `<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="7" fill="#156c3b"/><path d="m4.5 8.2 2.4 2.4 4.6-5" stroke="#fff" stroke-width="2" fill="none" stroke-linecap="round"/></svg>`,
  groggy: `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M11.5 10.5A6 6 0 0 1 6 2a6 6 0 1 0 8 7.6 5 5 0 0 1-2.5.9z" fill="#3a4660"/></svg>`,
  work: `<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="9.3" r="5.6" fill="none" stroke="#8a5200" stroke-width="2"/><path d="M8 9.3V6M6.3 1.6h3.4" stroke="#8a5200" stroke-width="2" stroke-linecap="round"/></svg>`,
};
const HL = { sharp: ['sharp', 'SHARP'], ready: ['ready', 'READY'], groggy: ['groggy', 'GROGGY'], train: ['work', 'NEEDS WORK'] };

// ---------- time and the cover
// A result stays face down until it is flipped here (remembered in this browser), or until it is 48 hours old:
// the same rule Derby Deck uses.
const FRESH_HOURS = 48, SEEN_KEY = 'bc_seen';
let SEEN = new Set(store.get(SEEN_KEY, []).map(String));
let RECOV = new Set(store.get('bc_recover', []).map(String));   // results covered again by hand: face down even past the 48 hours, until watched
let COV = {}, FD = [];                                    // horse id -> first covered date; face-down results, oldest first
function oldRace(r, now) {
  const m = /^(\d{4})-(\d\d)-(\d\d)(?:\s+(\d\d?):(\d\d))?/.exec((r && r.run_at) || '');
  if (!m) return false;
  return (now - new Date(+m[1], +m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0))) / 3600000 > FRESH_HOURS;
}
function recover() {
  COV = {}; FD = [];
  if (!S.results) return;
  const now = etNow();
  for (const r of S.results) {
    if (SEEN.has(String(r.raceid)) || (oldRace(r, now) && !RECOV.has(String(r.raceid)))) continue;
    FD.push(r);
    const d = isDate(r.run_at) ? r.run_at.slice(0, 10) : '0';
    if (!(r.id in COV) || d < COV[r.id]) COV[r.id] = d;
  }
  FD.sort((a, b) => (a.run_at || '') < (b.run_at || '') ? -1 : (a.run_at || '') > (b.run_at || '') ? 1 : 0);
}
/* THE one function that decides what is covered. Every screen asks it and nothing else.
   Returns the date (YYYY-MM-DD) from which this horse's races are still face down; '' when nothing of his is covered;
   '0' (everything) while the results list has not been read, because then we cannot know. */
function coveredSince(hid) { return S.results ? (COV[hid] || '') : '0'; }
function markSeen(rid) {
  SEEN.add(String(rid)); if (RECOV.delete(String(rid))) store.set('bc_recover', [...RECOV]);
  store.set(SEEN_KEY, [...SEEN].slice(-800));
  seenMark([rid], 's');
  recover(); snapshot();
  UI.seen();
}
// The flips are kept in this copy's data folder too (seen.json), so every window of it agrees: the PC window, a phone
// through the door, a window on another port. Each race carries its newest word, flipped ('s') or covered again ('c'),
// with when; the newest wins. This browser's own list still works when the copy cannot be reached.
const SEENLOG_KEY = 'bc_seenlog';
let SEENLOG = store.get(SEENLOG_KEY, {});
function seenMark(ids, st) {
  const now = Date.now(), marks = {};
  ids.forEach(id => { marks[String(id)] = SEENLOG[String(id)] = [st, now]; });
  seenKeep();
  api('/api/seen', { marks }, true).catch(() => {});
}
function seenKeep() {
  const keys = Object.keys(SEENLOG);
  if (keys.length > 1500) keys.sort((a, b) => SEENLOG[a][1] - SEENLOG[b][1]).slice(0, keys.length - 1500).forEach(k => delete SEENLOG[k]);
  store.set(SEENLOG_KEY, SEENLOG);
}
async function syncSeen() {
  const marks = {};                                       // what this browser knows: its own log, and flips from before the log (time 0)
  SEEN.forEach(id => { marks[id] = ['s', 0]; }); RECOV.forEach(id => { marks[id] = ['c', 0]; });
  Object.keys(SEENLOG).forEach(id => { marks[id] = SEENLOG[id]; });
  let got;
  try { got = await api('/api/seen', { marks: Object.fromEntries(Object.entries(marks).sort((a, b) => b[1][1] - a[1][1]).slice(0, 1500)) }, true); } catch (e) { return false; }
  if (!got || !got.marks) return false;
  SEENLOG = {}; SEEN = new Set(); RECOV = new Set();
  Object.entries(got.marks).forEach(([id, v]) => { SEENLOG[id] = v; (v[0] === 'c' ? RECOV : SEEN).add(id); });
  seenKeep(); store.set(SEEN_KEY, [...SEEN].slice(-800)); store.set('bc_recover', [...RECOV]);
  return true;
}

// What a horse's list row said the last time nothing of his was covered. This is how a sealed card can hold its
// record and earnings at the last watched race, and how the flip can say what changed.
const SNAP_KEY = 'bc_snap';
let SNAP = store.get(SNAP_KEY, {});
function snapshot() {
  if (!S.horses || !S.results) return;
  const next = {};
  for (const h of S.horses.horses) {
    if (coveredSince(h.id) === '') next[h.id] = { last: h.last || '', r: h.r, w: h.w, p: h.p, s: h.s, usd: h.usd, b: (h.badges || []).map(b => String(b.title || '')).slice(0, 30) };
    else if (SNAP[h.id]) next[h.id] = SNAP[h.id];
  }
  SNAP = next; store.set(SNAP_KEY, SNAP);
}

// ---------- reading a horse
const SURFKEY = s => ({ D: 'dirt', T: 'turf', P: 'poly' }[String(s || '').trim().charAt(0).toUpperCase()] || '');
const SURFREC = { dirt: 'Dirt', turf: 'Turf', poly: 'Poly' };
const isRoute = d => { const v = parseFloat(d); return isNaN(v) ? null : v >= 8; };        // a mile or more is a route
const raceType = t => String(t || '').split('|')[0].trim().toUpperCase();
const LEVEL = t => { t = raceType(t); if (/^G1/.test(t)) return 9; if (/^G2/.test(t)) return 8; if (/^G3/.test(t)) return 7; if (/^ST/.test(t)) return 6;
  if (/^O/.test(t)) return 5; if (/^A/.test(t)) return 4; if (/^S/.test(t)) return 3; if (/^MC/.test(t)) return 1; if (/^M/.test(t)) return 2; if (/^C/.test(t)) return 2; return null; };
function tagK(v) {                                        // '$7,500', '25k', 40000 -> '7.5K', '25K', '40K'
  const s = String(v == null ? '' : v).toLowerCase().replace(/[$,\s]/g, '');
  let n = parseFloat(s); if (isNaN(n) || n <= 0) return '';
  if (/k$/.test(s)) n *= 1000;
  return n >= 1000 ? (Math.round(n / 100) / 10) + 'K' : String(n);
}
function classOf(type, tag) {                             // frame and plate from the class of a race
  const t = raceType(type); if (!t) return null;
  const k = tagK(tag);
  if (/^G[123]/.test(t)) return { frame: 'grd', label: t.slice(0, 2) };
  if (/^ST/.test(t)) return { frame: 'stk', label: 'STK' };
  if (/^MC/.test(t)) return { frame: 'mdn', label: 'MCL' + (k ? ' ' + k : '') };   // maiden claiming, short: MCL 17K
  if (/^M/.test(t)) return { frame: 'mdn', label: 'MDN' };
  if (/^O/.test(t)) return { frame: 'alw', label: 'OPT CLM' };
  if (/^A/.test(t)) return { frame: 'alw', label: 'ALW' };
  if (/^S/.test(t)) return { frame: 'clm', label: 'STARTER' };
  if (/^C/.test(t)) return { frame: 'clm', label: 'CLM' + (k ? ' ' + k : '') };
  return { frame: '', label: t.slice(0, 8) };
}
const TYPENAME = { M: 'MAIDEN', MC: 'MDN CLAIMING', C: 'CLAIMING', A: 'ALLOWANCE', O: 'OPT CLAIMING', S: 'STARTER', ST: 'STAKES', G1: 'GRADE 1', G2: 'GRADE 2', G3: 'GRADE 3' };
let MIDNIGHT = { at: 0, t: 0 };
function daysOff(h) { if (!isDate(h.last)) return null; const now = Date.now(); if (now - MIDNIGHT.at > 1000) { const t = etNow(); t.setHours(0, 0, 0, 0); MIDNIGHT = { at: now, t: +t }; } return Math.max(0, Math.round((MIDNIGHT.t - new Date(h.last.slice(0, 10) + 'T00:00:00')) / 864e5)); }
let HBYID = { of: null, m: null };                         // a lookup by id, made again whenever the stable list is read again
const horseById = id => { if (!S.horses) return null; if (HBYID.of !== S.horses) HBYID = { of: S.horses, m: new Map(S.horses.horses.map(h => [h.id, h])) }; return HBYID.m.get(id) || null; };
// The site's horse list writes F (female), G (gelding) and M (male, not gelded: its own options box treats M and G as male
// and offers gelding only for M). Horse pages and lots may write the word instead (Filly, Mare, Colt, Gelding, Horse).
const sexOf = h => { const x = String(h && h.sex || '').trim(); return /^(f|filly|mare)/i.test(x) ? 'F' : /^g/i.test(x) ? 'G' : /^(m|c|h|r)/i.test(x) ? 'M' : ''; };
// the letter a racing form uses: F female, G gelding, C colt (4 and under) or H horse (5 and up) for an entire male
const sexLetter = (h, age) => { const k = sexOf(h), a = parseInt(age != null ? age : h && h.age, 10); return k === 'M' ? (a >= 5 ? 'H' : 'C') : k; };
const pronoun = h => sexOf(h) === 'F' ? 'her' : 'him';
const hisHer = h => pronoun(h) === 'her' ? 'her' : 'his';
const HisHer = h => pronoun(h) === 'her' ? 'Her' : 'His';
const entryOf = hid => (S.entries || []).find(e => e.id === hid) || (S.pending || []).find(e => e.id === hid) || null;
// A stakes or graded winner is foil; a Grade 1 winner is a prism. The site's own badges decide; "Stakes Placed" and "Grade Placed" do not count.
function foilOf(titles) {
  if (!Array.isArray(titles)) return null;
  const t = titles.map(x => String(x).toLowerCase());
  if (t.includes('grade 1 winner')) return { tier: 'p', cls: 'foil p prism', kind: 'Prism card', label: 'G1 PRISM', words: 'grade 1 winner' };           // the top tier: a true prism
  if (t.includes('grade 2 winner')) return { tier: 'g2', cls: 'foil g g2', kind: 'Gold foil card', label: 'G2 WINNER', words: 'grade 2 winner' };   // gold
  if (t.includes('grade 3 winner')) return { tier: 'g3', cls: 'foil g g3', kind: 'Silver foil card', label: 'G3 WINNER', words: 'grade 3 winner' };   // silver
  return t.includes('stakes winner') ? { tier: 's', cls: 'foil s', kind: 'Bronze foil card', label: 'STAKES WINNER', words: 'stakes winner' } : null;   // bronze
}
// The Fig is the average speed figure of a horse's last five watched races (it was three before). Never a lifetime average.
const FIG_RACES = 5;
/* The face of a horse card: every number a card, a rack slot or the mat may show, already held back to the last
   watched race when something of his is face down. Renderers take numbers from here and nowhere else. */
function face(h) {
  const since = coveredSince(h.id), isSealed = since !== '';
  const c = S.cards[h.id], rows = c && Array.isArray(c.pps) ? c.pps : null;
  const openRow = p => !isSealed || (isDate(p.date) && p.date < since);
  const open = rows ? rows.filter(openRow) : [], hid = rows ? rows.filter(p => !openRow(p)) : [];
  const f = { h, sealed: isSealed, since, rows: !!rows, loading: !!(c && c.loading), err: c && c.err || '', color: c && c.color || '', open, hidden: hid.length };
  const figs = open.slice(0, FIG_RACES).map(p => num(p.speed)).filter(v => v != null);
  f.nfig = figs.length;
  f.fig = figs.length ? figs.reduce((a, b) => a + b, 0) / figs.length : null;
  const d = figs.length > 1 ? figs[0] - figs[figs.length - 1] : 0;
  f.trend = d > 1.5 ? 'up' : d < -1.5 ? 'dn' : 'lv';
  f.last5 = open.slice(0, 5).map(p => p.fin);
  f.lastRace = open[0] || null;
  f.asof = f.lastRace ? f.lastRace.date : '';
  f.cls = f.lastRace ? classOf(f.lastRace.race, f.lastRace.tag) : null;
  // record and earnings
  let rec = null;
  const L = { r: +h.r || 0, w: +h.w || 0, p: +h.p || 0, s: +h.s || 0, usd: +h.usd || 0 };       // the site's list, as numbers
  if (!isSealed) rec = L;
  else if (since !== '0') {
    const listHasIt = isDate(h.last) && h.last >= since, sn = SNAP[h.id];
    if (!listHasIt) rec = L;                                                             // the list has not caught up with the race
    else if (sn && !(isDate(sn.last) && sn.last >= since)) rec = { r: +sn.r || 0, w: +sn.w || 0, p: +sn.p || 0, s: +sn.s || 0, usd: sn.usd == null ? null : +sn.usd || 0 };
    else if (rows && c.date === h.last) {                                                // take the covered races back off the list's record
      rec = { r: L.r, w: L.w, p: L.p, s: L.s, usd: null };
      for (const p of hid) { const n = parseInt(p.fin, 10); rec.r--; if (n === 1) rec.w--; else if (n === 2) rec.p--; else if (n === 3) rec.s--; }
      if (rec.r < 0 || rec.w < 0 || rec.p < 0 || rec.s < 0) rec = null;
    }
  }
  // Foil follows the same cover rule as the record: a face-down race must not give away a stakes win.
  let bt = (h.badges || []).map(b => String(b.title || ''));
  if (isSealed) {
    const listHasIt = since !== '0' && isDate(h.last) && h.last >= since, sn = SNAP[h.id];
    if (since === '0') bt = null;
    else if (listHasIt) bt = sn && Array.isArray(sn.b) && !(isDate(sn.last) && sn.last >= since) ? sn.b : null;
  }
  f.foil = foilOf(bt);
  f.rec = rec;
  f.itm = rec ? (rec.r ? Math.round(100 * (rec.w + rec.p + rec.s) / rec.r) : 0) : null;
  f.raced = rec ? rec.r > 0 : h.r > 0;
  // record by surface and trip, with the covered races taken back off
  let sp = null;
  if (rows && c.rec) {
    sp = {}; for (const k of ['Dirt', 'Turf', 'Poly', 'Sprint', 'Routes']) sp[k] = (c.rec[k] || [0, 0, 0, 0]).slice(0, 4).map(v => +v || 0);
    for (const p of hid) {
      const n = parseInt(p.fin, 10), keys = [SURFREC[SURFKEY(p.surf)], isRoute(p.dist) == null ? null : isRoute(p.dist) ? 'Routes' : 'Sprint'];
      for (const k of keys) { if (!k) continue; const a = sp[k]; a[0] = Math.max(0, a[0] - 1); if (n >= 1 && n <= 3) a[n] = Math.max(0, a[n] - 1); }
    }
  }
  f.split = sp;
  f.best = '';
  if (sp) { let top = -1, starts = 0; for (const k of ['dirt', 'turf', 'poly']) { const a = sp[SURFREC[k]]; if (a[0] < 3) continue; const rate = (a[1] + a[2] + a[3]) / a[0];
    if (rate > top || (rate === top && a[0] > starts)) { top = rate; starts = a[0]; f.best = k; } } }
  f.days = isSealed ? null : daysOff(h);
  return f;
}
/* How the horse feels (the site's health picture), apart from what is booked for it. Colour on a ring inside
   the card and on the bottom strip; the word always shows too. Needs training is grey, with no ring. */
const COND = { sharp: ['SHARP', '#15803d'], ready: ['READY', '#1d4ed8'], groggy: ['GROGGY', '#b45309'], rest: ['NEEDS REST', '#c2410c'],
  injured: ['INJURED', '#b91c1c'], sick: ['SICK', '#7e22ce'], train: ['NEEDS TRAINING', ''] };
const COND_ORDER = ['sharp', 'ready', 'groggy', 'rest', 'injured', 'sick', 'train'];
const condOf = h => COND[h && h.health] ? { k: h.health, word: COND[h.health][0], color: COND[h.health][1] } : { k: '', word: String(h && h.health_label || '').toUpperCase(), color: '' };
const UNWELL = { groggy: 1, rest: 1, injured: 1, sick: 1 };
/* Where how he feels and what is booked do not fit: entered but unwell (flag '!', to the front of the hand), or sharp
   with nothing booked (flag 'HOT?'). */
function clashOf(h, n) {
  n = n || need(h); const c = condOf(h);
  if (n.g === 'ent' && UNWELL[c.k]) return { flag: '!', bad: true, why: c.word.toLowerCase() + ' but entered' };
  if ((n.g === 'ready' || n.g === 'sharpr') && c.k === 'sharp') return { flag: 'HOT?', bad: false, why: 'sharp, no race booked: a hot race?' };
  return null;
}
/* The bottom strip: the condition word, then the plan in a few words. */
function stripOf(h, n, e) {
  n = n || need(h); const c = condOf(h), d = x => shortDate(x);
  let word = c.word, plan = '';
  switch (n.g) {
    case 'sealed': plan = 'ran · result waiting'; break;
    case 'ent': word = (word ? word + ' · ' : '') + 'ENT'; plan = e ? [e.track, isDate(e.run_at) ? d(e.run_at.slice(0, 10)) : (typeof runsWord === 'function' ? runsWord(e.close_run) : e.close_run)].filter(Boolean).join(' ') : 'entered'; break;
    case 'farm': plan = isDate(h.train_date) ? 'farm to ' + d(h.train_date) : 'on the farm'; break;
    case 'leave': plan = 'farm · can leave'; break;
    case 'auc': plan = 'at auction'; break;
    case 'trainup': plan = 'training to ' + d(h.train_date); break;
    case 'sharpr': plan = 'training to ' + d(h.train_date); break;
    case 'untr': plan = 'no starts yet'; break;
    case 'work': plan = isDate(h.train_date) ? 'trained to ' + d(h.train_date) : 'no date set'; break;
    default: plan = 'no race booked';
  }
  if (!word) word = String(h.plan_label || '').toUpperCase();
  return { c, word, plan, clash: clashOf(h, n) };
}
/* What a horse needs from its trainer. Drives the hand and the rack's groups. Uses the site's plan and health and the cover only. */
function need(h) {
  if (coveredSince(h.id) !== '') return { g: 'sealed' };
  if (h.plan === 'entered' || S.played[h.id] === 'entered') return { g: 'ent' };      // entered, on the site's list or a moment ago from here
  if (h.plan === 'farmb') return { g: 'leave', hand: 2, tag: 'CAN LEAVE FARM', short: 'CAN LEAVE FARM' };
  if (h.plan === 'farm') return { g: 'farm' };
  if (h.plan === 'auction') return { g: 'auc' };                                     // listed in the auction: nothing to do but wait
  // A training date still ahead ("Horse is training" on the site). A sharp one can race now, so he has his own group
  // that needs you: SHARP, NEEDS RACE, with his training date on the strip. Any other condition waits under In
  // training, ready horses included (Dec 14: big stables have hundreds of those).
  const d = daysOff(h), ds = d == null ? '' : ' · ' + d + (d === 1 ? ' day' : ' days');
  if (isDate(h.train_date) && h.train_date > ymd(new Date()))
    return h.health === 'sharp' ? { g: 'sharpr', hand: 1.5, tag: 'SHARP · NEEDS RACE · TRAINING TO ' + shortDate(h.train_date).toUpperCase(), short: 'SHARP' + ds } : { g: 'trainup' };
  if (h.health === 'sharp') return { g: 'ready', hand: 0, tag: 'SHARP · NO ENTRY' + (d == null ? '' : ds + ' since race'), short: 'SHARP' + ds };
  if (h.health === 'ready') return { g: 'ready', hand: 1, tag: 'READY · NO ENTRY' + (d == null ? '' : ds + ' since race'), short: 'READY' + ds };
  if (h.health === 'train') return h.r > 0 ? { g: 'work', hand: 3, tag: 'NEEDS WORK', short: 'NEEDS WORK' } : { g: 'untr', hand: 4, tag: 'UNTRAINED', short: 'UNTRAINED' };
  if (h.health === 'groggy') return { g: 'rest' };
  return { g: 'other' };
}
// ---------- flags: the site's own mark on a horse. One training date can then be set for every flagged horse at once.
const isFlagged = h => !!(h && h.flag);
const flaggedList = () => (S.horses ? S.horses.horses : []).filter(isFlagged).sort((a, b) => a.name.localeCompare(b.name));
// The site flags a horse that is untrained, in training or free. Not one on the farm (there the same press brings the horse
// back), entered or at auction. The server checks it again.
function canFlag(h) {
  const m = (h.actions || {}).mgmt || {}, dw = [h.dowhat, m.dowhat];
  if (h.foreign || ['farm', 'farmb', 'entered', 'auction'].includes(h.plan) || S.played[h.id] === 'entered') return false;
  if (h.status !== 'A' || (m.status && m.status !== 'A') || dw.includes('R')) return false;
  return isFlagged(h) || dw.includes('N') || h.plan === 'train' || (isDate(h.train_date) && h.train_date > ymd(new Date()));
}
// "Not today" is gone. Nothing is set aside any
// more, and a set-aside list an older deck kept in this browser is ignored, so no horse stays hidden.
const SKIP_KEY = 'bc_skip';
function skipIds() { return []; }
function skipAdd() {}
function skipClear() { store.set(SKIP_KEY, { day: ymd(new Date()), ids: [] }); }
// The hand holds the whole stable: the cards that need you first, as before, then the rest behind them.
const HAND_REST = { sealed: [5, 'RESULT WAITING', 'RESULT WAITING'], ent: [6, 'ENTERED', 'ENTERED'], rest: [7, 'GROGGY · NO ENTRY', 'GROGGY'], trainup: [7.5, 'IN TRAINING', 'IN TRAINING'], other: [8, '', ''], farm: [9, 'ON FARM', 'ON FARM'] };
// The desktop wheel (HAND_GROUPED) sorts the cards that need you into three groups: ready with no entry (sharp and ready
// together), needs training, can leave the farm. Inside a group the longest since a race comes first and a horse that
// has never raced goes last. The phone keeps its own order.
// In training: earliest training date first (the default), or by condition (ready, groggy, needs rest, sick, injured,
// then date). The choice is kept in bc_trsort on each screen (Dec 15).
const TR_COND = ['sharp', 'ready', 'groggy', 'rest', 'sick', 'injured'];
const trSortMode = () => store.get('bc_trsort', 'date') === 'cond' ? 'cond' : 'date';
function trainCmp(a, b) {
  const byDate = String(a.train_date || '').localeCompare(String(b.train_date || ''));
  const ci = h => { const i = TR_COND.indexOf(condOf(h).k); return i < 0 ? TR_COND.length : i; }, byCond = ci(a) - ci(b);
  return (trSortMode() === 'cond' ? byCond || byDate : byDate || byCond) || String(a.name || '').localeCompare(String(b.name || ''));
}
// On farm: all of them (the ones whose farm time is up as well, first), or only those still staying. Remembered.
const farmAll = () => store.get('bc_farmall', 'all') !== 'staying';
const farmList = G => farmAll() ? (G.leave || []).concat(G.farm || []) : (G.farm || []);
const HAND_GROUP = { ready: [0, 'READY, NO ENTRY'], sharpr: [0.8, 'SHARP, NEEDS RACE'], work: [1, 'NEEDS TRAINING'], untr: [1, 'NEEDS TRAINING'], leave: [2, 'CAN LEAVE FARM'] };
function handList() {
  if (!S.horses || !S.results) return [];
  const skip = new Set(skipIds()), grouped = typeof HAND_GROUPED !== 'undefined' && HAND_GROUPED;
  return S.horses.horses.map(h => {
    const n = need(h);
    if (n.hand != null) { const g = grouped && HAND_GROUP[n.g]; return { h, n, rank: g ? g[0] + (n.g === 'ready' && n.hand === 1 ? .5 : 0) : n.hand, grp: g ? g[1] : '', needs: true }; }   // sharp before ready in the desktop wheel too
    // An entered horse never needs you, however he feels: he is booked. A groggy or sick one keeps its '!' on the card
    // and row (clashOf) so it shows, but it is not on the needs list or at the front of the hand (Dec 13).
    const r = HAND_REST[n.g] || HAND_REST.other, e = n.g === 'ent' ? entryOf(h.id) : null;
    const tag = n.g === 'ent' && e ? 'ENTERED · ' + [e.track, e.type, e.close_run].filter(Boolean).join(' ').toUpperCase()
      : n.g === 'farm' && isDate(h.train_date) ? 'ON FARM · UNTIL ' + shortDate(h.train_date).toUpperCase()
      : n.g === 'trainup' ? 'IN TRAINING · UNTIL ' + shortDate(h.train_date).toUpperCase() : r[1] || String(h.plan_label || h.health_label || '').toUpperCase();
    return { h, n: Object.assign({}, n, { tag, short: r[2] || tag }), rank: r[0], needs: false };
  }).filter(x => !skip.has(x.h.id)).map(x => (x.d = daysOff(x.h) ?? -1, x))
    .sort((a, b) => a.rank - b.rank || (a.n.g === 'farm' || a.n.g === 'trainup' ? String(a.h.train_date || '').localeCompare(String(b.h.train_date || '')) : 0) || b.d - a.d || a.h.name.localeCompare(b.h.name));
}
// Card rows arrive one at a time, in the order the page asks for them (UI.want). The screen never waits for them.
const TRICKLE = 4000;                                       // a big stable's off-screen cards: one read every 4 seconds, after the screen's cards
async function fillCards() {
  if (S.cardBusy) return; S.cardBusy = true;
  try {
    for (let i = 0; i < 400; i++) {
      while (FRONT > 0) await new Promise(r => setTimeout(r, 60));
      let h = UI.want(); if (!h) break;
      if (S.cardSlow) {                                     // nothing on screen is waiting: wait, then ask again (the screen may have moved)
        for (let w = 0; w < TRICKLE / 250; w++) { await new Promise(r => setTimeout(r, 250)); h = UI.want(); if (!h || !S.cardSlow) break; }   // a card that comes on screen goes first
        while (FRONT > 0) await new Promise(r => setTimeout(r, 60));
        h = UI.want(); if (!h) break;
        if (S.cardSlow) i--;                                 // the slow trickle does not use up the 400 reads a call may make
      }
      S.cards[h.id] = { loading: true, _last: h.last };
      let row;
      try { row = await api('/api/card?id=' + encodeURIComponent(h.id) + '&last=' + encodeURIComponent(isDate(h.last) ? h.last.slice(0, 10) : ''), undefined, true); }
      catch (e) { row = { err: e.message }; if (/log in/i.test(e.message)) { delete S.cards[h.id]; break; } }
      row._last = h.last; S.cards[h.id] = row;
      UI.card(h.id);
    }
  } finally { S.cardBusy = false; }
}
function cardFromPage(h, p) {                              // the same row /api/card gives, cut from a full horse page already read
  const rec = {}; (p.record || []).forEach(r => { if (['Dirt', 'Turf', 'Poly', 'Sprint', 'Routes'].includes(r.label)) rec[r.label] = [r.r, r.w, r.p, r.s]; });
  const pps = (p.pps || []).slice(0, 8).map(x => ({ date: x.Date || '', track: x.Trk || '', surf: x.Surf || '', dist: x.Dst || '', race: x.Race || '', tag: (x.detail || {})['Claim Price'] || '',
    fin: (x.fin_split || ['', ''])[0], field: x.In || '', speed: x.speed || '' }));
  return { id: h.id, date: pps[0] ? pps[0].date : '', color: p.color || '', rec, pps, _last: h.last };
}

// ---------- results: what both pages need to show a result and to say what a flip changed
function resultLine(r) {
  const c = classOf(r.type, r.tag), surf = SURFKEY(r.surface);
  return [r.track, c ? c.label : r.type, String(r.dist || '').toLowerCase() + (surf ? ' ' + surf : '')].filter(Boolean).join(' · ');
}
const ranText = r => isDate(r.run_at) ? `${dayName(tzDay(r.run_at))}${clock(r.run_at) ? ', ' + clock(r.run_at) + tzWord() : ''}` : '';
// lengths as the site writes them ('2¼', 'nk', 'hd') to a number; null when it is not one
function lengths(s) {
  s = String(s || '').trim().toLowerCase(); if (!s) return 0;
  const w = { nk: .25, neck: .25, hd: .1, head: .1, ns: .05, nse: .05, nose: .05, dh: 0 }; if (s in w) return w[s];
  const m = /^(\d+)?\s*([¼½¾])?$/.exec(s); if (!m || (!m[1] && !m[2])) return null;
  return +(m[1] || 0) + ({ '¼': .25, '½': .5, '¾': .75 }[m[2]] || 0);
}
const lenWord = s => { const v = lengths(s); return v == null || !/\d|[¼½¾]/.test(s) ? esc(s) : esc(s) + (v > 1 ? ' lengths' : ' length'); };
// The two replay viewers on the site, by race number. Nothing else is ever built into an address.
const replay = (rid, k) => /^\d+$/.test(String(rid)) ? `https://rc.derbyfever.com/replay/viewer_${k}d/viewer_${k}d.py?raceid=${rid}` : '';
// Results flipped today, kept in this browser, so the page can show them again without asking the site.
const FLIP_KEY = 'bc_flips';
function flipsToday() { const v = store.get(FLIP_KEY, null); return v && v.day === ymd(new Date()) && Array.isArray(v.list) ? v.list : []; }
function flipAdd(r) { const l = flipsToday().filter(x => !(x.raceid === r.raceid && x.id === r.id)); l.push({ raceid: r.raceid, id: r.id }); store.set(FLIP_KEY, { day: ymd(new Date()), list: l.slice(-40) }); }
// What a flip changed on the horse's own card. b is what his card held just before the cover came off.
function changeRows(r, b) {
  const h = horseById(r.id), rows = [];
  if (!h) return [['Card', 'This horse is not in your stable list now.']];
  const d = (r.run_at || '').slice(0, 10), a = face(h), listHas = isDate(h.last) && h.last >= d;
  const arrow = a.trend === 'up' ? ' ▲' : a.trend === 'dn' ? ' ▼' : ' ▶';
  if (b && b.rec && listHas) rows.push(['Record', `${b.rec.r}-${b.rec.w}-${b.rec.p}-${b.rec.s} → ${a.rec.r}-${a.rec.w}-${a.rec.p}-${a.rec.s}`]);
  if (b && b.rec && b.rec.usd != null && listHas) rows.push(['Earned', `${money(b.rec.usd)} → ${money(a.rec.usd)}`]);
  if (a.fig != null && a.open.some(p => p.date === d)) rows.push([`Fig (mean of last ${a.nfig})`, (b && b.fig != null ? b.fig.toFixed(1) + ' → ' : '') + a.fig.toFixed(1) + arrow]);
  if (a.days != null && listHas) rows.push(['Days since race', String(a.days)]);
  if (b && b.badges && listHas) { const nw = (h.badges || []).map(x => String(x.title || '')).filter(t => t && !b.badges.includes(t)); rows.push(['Badges', nw.length ? 'new: ' + nw.join(', ') : 'none new']); }
  if (!rows.length) rows.push([HisHer(h) + ' card', 'The site\'s list has not caught up with this race yet.']);
  return rows;
}

// ---------- Race Finder criteria: the names, checks and comparisons both pages use
const RF_TYPES = [['A', 'Allowance'], ['C', 'Claiming'], ['O', 'Optional'], ['S', 'Starter'], ['ST', 'Stakes'], ['G3', 'Grade 3'], ['G2', 'Grade 2'], ['G1', 'Grade 1']];
const RF_DAYS = ['0', '1', '2', '3', '7', '14', '21', '30', '60', '90', '180', '365'];
const RF_NAMES = { surfaces: 'Surface', racetypes: 'Race types', travel: 'Travel', lowdist: 'Shortest trip', hidist: 'Longest trip', lowdays: 'Runs in, from', hidays: 'Runs in, to',
  lowclaim: 'Lowest claiming price', hiclaim: 'Highest claiming price', lowotp: 'Off-track % from', hiotp: 'Off-track % to', allages: 'All ages', allsexes: 'All sexes', includealw: 'Non-maiden allowance', cond: 'Condition' };
const rfCopy = o => JSON.parse(JSON.stringify(o || {}));
const rfClean = o => { const c = rfCopy(o); Object.keys(c).forEach(k => { if (/_options$/.test(k)) delete c[k]; }); return c; };
const rfNorm = (k, v) => k === 'racetypes' ? [...(v || [])].sort().join(',') : k === 'surfaces' ? String(v || '').split('').sort().join('') : ['allages', 'allsexes', 'includealw'].includes(k) ? (v ? '1' : '0') : String(v == null ? '' : v);
const rfDiff = (a, b) => Object.keys(RF_NAMES).filter(k => rfNorm(k, a[k]) !== rfNorm(k, b[k])).map(k => [k, a[k], b[k]]);
function rfEdited(id) { const e = S.rfs[id], pg = S.pages[id]; return !!(e && pg && rfDiff(pg.rafi || {}, e).length); }
function rfShow(k, v) {
  if (k === 'surfaces') return String(v || '').split('').map(c => ({ D: 'dirt', T: 'turf', P: 'poly' }[c])).filter(Boolean).join(', ') || 'none';
  if (k === 'racetypes') return (v || []).map(t => (RF_TYPES.find(x => x[0] === t) || [0, t])[1]).join(', ') || 'none';
  if (k === 'travel') return { R: 'Regional', C: 'Hemisphere', G: 'Global' }[v] || String(v || '');
  if (['allages', 'allsexes', 'includealw'].includes(k)) return v ? 'on' : 'off';
  if (k === 'cond') return { A: 'All races', Y: 'A condition or local', N: 'Neither' }[v] || String(v || '');
  if (k === 'lowclaim' || k === 'hiclaim') return isNaN(Number(v)) ? String(v) : '$' + Number(v).toLocaleString('en-US');
  return String(v == null ? '' : v);
}
function rfProblems(f) {
  const out = [];
  if (!String(f.surfaces || '')) out.push('Tick at least one surface.');
  if (!(f.racetypes || []).length) out.push('Tick at least one race type.');
  [['lowdist', 'hidist', 'The shortest trip is longer than the longest.'], ['lowdays', 'hidays', 'The first day is after the last day.'], ['lowclaim', 'hiclaim', 'The lowest claiming price is above the highest.'], ['lowotp', 'hiotp', 'The off-track range runs backwards.']]
    .forEach(([a, b, msg]) => { const x = parseFloat(f[a]), y = parseFloat(f[b]); if (!isNaN(x) && !isNaN(y) && x > y) out.push(msg); });
  return out;
}
function rfOpts(list, cur, fmt) {
  const l = (list || []).map(String); if (cur != null && cur !== '' && !l.includes(String(cur))) l.push(String(cur));
  return l.map(v => `<option value="${esc(v)}" ${String(cur) === v ? 'selected' : ''}>${esc(fmt ? fmt(v) : v)}</option>`).join('');
}

// ---------- Yaps: the site's news posts. While a page is open and showing, it asks the app for the yap list every two
// minutes (the app reads the site about once in that time, however many pages ask). A yap not seen before calls onNew
// once; the first look ever only marks what is there as seen. Unread counts what came in since the list was last opened.
// Both sets are kept in this browser only.
const YAPS = { list: null, err: '', onNew: null, onList: null, timer: 0, busy: false };
const YAP_EVERY = 120000;
const yapGet = (k, d) => { try { const v = JSON.parse(localStorage.getItem(k) || 'null'); return v == null ? d : v; } catch (e) { return d; } };
const yapPut = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} };
function yapUnread() {
  const last = yapGet('bc_yapopen', '');
  return (YAPS.list || []).filter(y => y.at > last).length;
}
function yapOpened() { if (YAPS.list && YAPS.list.length) yapPut('bc_yapopen', YAPS.list[0].at); if (YAPS.onList) YAPS.onList(); }
async function yapCheck() {
  if (YAPS.busy || document.hidden) return;
  YAPS.busy = true;
  try {
    const got = await api('/api/yaps', undefined, true), list = (got && got.yaps) || [];
    const seen = yapGet('bc_yapseen', null);
    if (seen === null) {   // first look on this browser: nothing is news yet
      yapPut('bc_yapseen', list.map(y => y.id)); if (list.length) yapPut('bc_yapopen', list[0].at);
    } else {
      const fresh = list.filter(y => !seen.includes(y.id));
      if (fresh.length) {
        yapPut('bc_yapseen', fresh.map(y => y.id).concat(seen).slice(0, 200));
        if (YAPS.onNew) try { YAPS.onNew(fresh); } catch (e) {}
      }
    }
    YAPS.list = list; YAPS.err = '';
  } catch (e) { YAPS.err = e.message; }
  YAPS.busy = false;
  if (YAPS.onList) try { YAPS.onList(); } catch (e) {}
}
function yapWatch(onNew, onList) {
  YAPS.onNew = onNew; YAPS.onList = onList;
  clearInterval(YAPS.timer); YAPS.timer = setInterval(yapCheck, YAP_EVERY);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) yapCheck(); });
  yapCheck();
}
function yapStop() { clearInterval(YAPS.timer); YAPS.timer = 0; YAPS.list = null; }

// The Residency log: every move every residency makes, from the site's Residency log (last 7 days), checked
// every 3 minutes while the Deck is open, the same way as the Yaps. New events can be followed for some residencies only
// (bc_rezfollow, empty = all): only those raise the banner and the count. Kept in this browser only.
const REZ = { list: null, rez: [], total: null, err: '', onNew: null, onList: null, timer: 0, busy: false, read: 0 };
const REZ_EVERY = 180000;
const rezFollow = () => { const f = yapGet('bc_rezfollow', []); return Array.isArray(f) ? f.filter(x => /^\d{1,6}$/.test(String(x))).map(String) : []; };
const rezFollowed = e => { const f = rezFollow(); return !f.length || f.includes(String(e.rez_id)); };
function rezUnread() {
  const last = yapGet('bc_rezopen', '');
  return (REZ.list || []).filter(e => e.at > last && rezFollowed(e)).length;
}
function rezOpened() { if (REZ.list && REZ.list.length) yapPut('bc_rezopen', REZ.list[0].at); if (REZ.onList) REZ.onList(); }
// The kind of move, for the filter chips: members, races, credits and cards, horses.
function rezKind(e) {
  const w = String(e.what || '').toLowerCase();
  return /join|left|leave|switch|asked|approv|declin|staff|backing|mark/.test(w) ? 'members' : /race|field|rename/.test(w) ? 'races'
    : /credit|card|paid|point/.test(w) ? 'money' : /horse|foal|lease|bred|mare/.test(w) ? 'horses' : 'other';
}
async function rezCheck() {
  if (REZ.busy || document.hidden) return;
  REZ.busy = true;
  try {
    const got = await api('/api/rezlog?days=7', undefined, true), list = (got && got.events) || [];
    const seen = yapGet('bc_rezseen', null);
    if (seen === null) {   // first look on this browser: nothing is news yet
      yapPut('bc_rezseen', list.map(e => e.id).slice(0, 400)); if (list.length) yapPut('bc_rezopen', list[0].at);
    } else {
      const fresh = list.filter(e => !seen.includes(e.id));
      if (fresh.length) {
        yapPut('bc_rezseen', fresh.map(e => e.id).concat(seen).slice(0, 400));
        const mine = fresh.filter(rezFollowed);
        if (mine.length && REZ.onNew) try { REZ.onNew(mine); } catch (e) {}
      }
    }
    REZ.list = list; REZ.rez = (got && got.residencies) || REZ.rez; REZ.total = got && got.total; REZ.read = got && got.read || 0; REZ.err = '';
  } catch (e) { REZ.err = e.message; }
  REZ.busy = false;
  if (REZ.onList) try { REZ.onList(); } catch (e) {}
}
function rezWatch(onNew, onList) {
  REZ.onNew = onNew; REZ.onList = onList;
  clearInterval(REZ.timer); REZ.timer = setInterval(rezCheck, REZ_EVERY);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && REZ.timer) rezCheck(); });
  rezCheck();
}
function rezStop() { clearInterval(REZ.timer); REZ.timer = 0; REZ.list = null; }
// One line for a banner or a phone row: what happened, to whom, and the detail.
const rezLine = e => [e.stable ? e.stable + ': ' + String(e.what || '').toLowerCase() : e.what, e.detail, e.backing ? 'backing ' + e.backing : ''].filter(Boolean).join(' · ');

// Race Finder: the EPnt and Trv (Pt) the site shows on each row. The hidden inputs with the same names are always 0,
// so the shown columns are what counts (checked on the live Race Finder, Nov 28).
function rfPts(v) { const m = String(v == null ? '' : v).replace(/\u00a0/g, ' ').match(/-?\d+(?:\.\d+)?/); return m ? m[0] : ''; }
function raceEpnt(r) { return rfPts(r && r.epnt_shown) || rfPts(r && r.enter && r.enter.epnt) || '0.0'; }
function raceTrv(r) { return rfPts(r && r.travel) || rfPts(r && r.enter && r.enter.trvpnt) || '0'; }

// A hosted copy's front door: sign this browser out of Derby Deck (the page's own rules allow no form posts, so a fetch),
// then go to its sign-in page. The game login on the server is not touched.
async function deckSignOut() {
  try { await fetch('/logout', { method: 'POST', redirect: 'manual', credentials: 'same-origin' }); } catch (e) {}
  location.replace('/login');
}

// The Race Finder's conditions column: a claiming price comes as "75k", written "$75K" like a racing form.
// The site's own page for a horse, opened in this browser (its own login to the site). Nothing is sent from Derby Deck.
const SITE = 'https://rc.derbyfever.com';
const siteCardUrl = id => SITE + '/python/_incFiles/horsepage/incFunctions_horsepage_will.py?' + new URLSearchParams({ bigboi: 'y', longid: id, masterstable: (S.status && S.status.user) || '' }).toString();
// A claiming race's price goes in its title with any condition after it: MCL $75K, CLM $15K NW2L; any other race
// takes its condition: ALLOWANCE NW1x. The site's conditions column carries the price as "15k", alone or
// after the condition ("NW2L 15k"); the claim price input is used when the column has none.
function raceTitle(r) {
  const t = raceType(r.type), cnd = String(r.cond || '').trim(), pm = cnd.match(/(?:^|\s)(\d+(?:\.\d+)?)k(?=\s|$)/i), rest = (pm ? cnd.replace(pm[0], ' ') : cnd).replace(/\s+/g, ' ').trim();
  const cp = pm ? pm[1] : Number(r.enter && r.enter.claimprice) > 0 ? String(Math.round(Number(r.enter.claimprice) / 1000)) : '';
  const clm = (t === 'C' || t === 'MC') && cp ? `$${cp}K` : '';
  return clm ? [(t === 'MC' ? 'MCL' : 'CLM'), clm, rest].filter(Boolean).join(' ') : [(TYPENAME[t] || t), pm ? condTxt(pm[1] + 'k') : '', rest].filter(Boolean).join(' ');
}
function condTxt(c) { const t = String(c || '').trim(), m = t.match(/^(\d+(?:\.\d+)?)k$/i); return m ? '$' + m[1] + 'K' : t; }

/* Buying a race (table mat and phone sheet): the site's choices from horse_eligibility_get.py, and the price the way the
   site's own page works it out. The site checks the race and the price again before it buys. */
const RS_SURF = { D: 'Dirt', T: 'Turf', P: 'Poly' };
const rsType = c => TYPENAME[c] ? TYPENAME[c].charAt(0) + TYPENAME[c].slice(1).toLowerCase() + ' (' + c + ')' : c;
const rsScaled = (f, places) => { const micro = Math.round(Number(f) * 1e6), div = Math.pow(10, 6 - places); return Math.floor((micro + div / 2) / div); };
const rsStep = (cost, f, places) => (f === null || f === undefined || f === '' || !isFinite(Number(f))) ? cost : Math.floor((cost * rsScaled(f, places) + Math.pow(10, places) / 2) / Math.pow(10, places));
const rsCeil = (cost, f) => (f === null || f === undefined || f === '' || !isFinite(Number(f))) ? cost : Math.floor((cost * rsScaled(f, 3) + 999) / 1000);
function rsParts(b) {
  const pk = b.pick, s = b.sel, tr = pk.tracks.find(t => t.track_id === s.track) || null;
  const rt = tr ? tr.racetypes.find(x => x.racetype === s.rt) || null : null;
  return { tr, rt, cond: rt ? rt.conds.find(c => c.id === s.cond) || null : null, tag: rt ? rt.tags.find(g => g.id === s.tag) || null : null,
    age: pk.ages.find(a => a.id === s.age) || null, dist: pk.dists.find(d => d.id === s.dist) || null };
}
// The price, worked out the way the site's own page does (shl_rsCalcCost); the site checks the number again.
function rsCost(b) {
  const pr = b.pick.profile, x = rsParts(b);
  if (!x.tr || !x.rt) return null;
  let c = parseInt(pr.base_cost, 10) || 20;
  c = rsStep(c, x.tr.factor_cost, 2); c = rsStep(c, x.rt.factor_cost, 2);
  if (x.cond) c = rsStep(c, x.cond.factor_cost, 2);
  if (x.age) c = rsStep(c, x.age.factor_cost, 2);
  if (b.sel.local) c = rsStep(c, pr.local_factor_cost || 1.5, 2);
  c = rsStep(c, pr.days_out_factor, 2);
  c = Math.floor(c / 5) * 5; c = Math.max(pr.cost_min || 15, Math.min(pr.cost_max || 100, c));
  return b.sel.pay === 'cards' ? rsCeil(c, pr.card_factor || 1) : c;
}
function rsPayOptions(pr) { return pr.pay_currency === 'both' ? ['credits', 'cards'] : pr.pay_currency === 'cards' ? ['cards'] : ['credits']; }
// Pick the race type's first choices again, the way the site's page does when the track or type changes.
function rsReset(b, level) {
  const pk = b.pick, s = b.sel;
  if (level <= 0) { const tr = pk.tracks.find(t => t.track_id === s.track) || pk.tracks[0]; s.track = tr ? tr.track_id : 0; s.rt = tr && tr.racetypes[0] ? tr.racetypes[0].racetype : ''; }
  const x = rsParts(b);
  if (level <= 1) {
    s.surf = x.rt && x.rt.surfaces.length ? x.rt.surfaces[0] : '';
    const cs = x.rt ? x.rt.conds : [];
    let d = null; cs.forEach(c => { if (String(c.lxc).toUpperCase() === 'E' && (d === null || c.wins < d.wins)) d = c; });
    if (!d) d = cs.find(c => String(c.desc).trim().toLowerCase() === 'open') || cs[0] || null;
    s.cond = d ? d.id : 0;
    if (!x.rt || !x.rt.locals || b.hot) s.local = false;
  }
  if (level <= 2) { const t2 = rsParts(b).rt; s.tag = t2 && t2.tags[0] ? t2.tags[0].id : 0; }
}
// The picks start from the horse's last race (it may have shipped across the country to run there): same
// track if the site offers it, then the same race type, surface, distance, age group, sex and claim tag where each is on
// offer. Anything the site does not offer for this day stays on the first choice. Returns a short line saying what was
// matched, for the screen. pp is the newest past race from the horse page (Trk, Race, Surf, Dst, Age, Sex, Claim Price).
function rsFromLast(b, pp, filly) {
  if (!pp || !b || !b.pick) return '';
  const pk = b.pick, s = b.sel, got = [];
  const tr = pk.tracks.find(t => String(t.code).toUpperCase() === String(pp.Trk || '').trim().toUpperCase());
  if (!tr) return '';
  s.track = tr.track_id; s.rt = tr.racetypes[0] ? tr.racetypes[0].racetype : ''; got.push(tr.code);
  const race = String(pp.Race || (pp.detail && pp.detail['Race Type']) || '').trim().toUpperCase();
  const rt = tr.racetypes.find(r => String(r.racetype).toUpperCase() === race);
  if (rt) { s.rt = rt.racetype; got.push(rsType(rt.racetype)); }
  rsReset(b, 1);
  const x = rsParts(b), sf = String(pp.Surf || '').trim().charAt(0).toUpperCase();
  if (x.rt && x.rt.surfaces.includes(sf)) { s.surf = sf; got.push(RS_SURF[sf].toLowerCase()); }
  const want = parseFloat(pp.Dst);
  if (want > 0 && pk.dists.length) {
    const d = pk.dists.reduce((a, z) => Math.abs(+z.dist - want) < Math.abs(+a.dist - want) ? z : a);
    if (Math.abs(+d.dist - want) < 0.01) { s.dist = d.id; got.push(d.dist + 'f'); }
  }
  const ag = String(pp.Age || '').trim().toUpperCase(), an = parseInt(ag, 10), up = /U|\+|UP/.test(ag);
  if (an) { const a = pk.ages.find(z => { const t = String(z.age).toUpperCase(); return parseInt(t, 10) === an && /U|\+|UP/.test(t) === up; }); if (a) { s.age = a.id; got.push(a.age); } }
  if (filly) s.sex = String(pp.Sex || '').trim().toUpperCase() === 'F' ? 'F' : 'A';
  const cp = parseFloat(String((pp.detail && pp.detail['Claim Price']) || '').replace(/[^0-9.]/g, ''));
  if (cp > 0 && x.rt && x.rt.tags.length) {
    const g = rsParts(b).rt.tags.find(z => +z.tag === Math.round(cp * 1000));
    if (g) { s.tag = g.id; got.push('$' + Number(g.tag).toLocaleString('en-US') + ' tag'); }
  }
  return got.join(', ');
}

/* Balances held while results are face down: g-cards, points and credits move when a race pays out, so a
   live number could tell you where you finished before you flip. While any result is face down, every balance the Deck
   shows is the one it last saw with nothing face down (kept in bc_wallet). Only what is shown is held: buy and bid
   checks still use the live numbers, and the site has the final say. */
const WALLET_KEY = 'bc_wallet';
// Held while results are face down, and also from a race's post time until its result shows up: the site pays
// g-cards, credits and points when the race runs, before the result reaches My Entries, so a count that did or didn't
// move in that gap gave the finish away. An entry whose post time has passed but is still on the entries list counts.
const etStamp = v => { const m = /^(\d{4}-\d\d-\d\d)(?:\s+(\d\d?):(\d\d))?/.exec(v || ''); return m ? m[1] + ' ' + String(m[2] || '00').padStart(2, '0') + ':' + (m[3] || '00') : ''; };
const etNowStamp = () => { const now = etNow(); return ymd(now) + ' ' + String(now.getHours()).padStart(2, '0') + ':' + String(now.getMinutes()).padStart(2, '0'); };
function ranUnseen() {
  const p = etNowStamp();
  return ((typeof S !== 'undefined' && S.entries) || []).some(e => { const t = etStamp(e.run_at); return t && t <= p; });
}
const walletHeld = () => (Array.isArray(FD) && FD.length > 0) || ranUnseen();
// When the hold starts: the post time of the oldest face-down result, or of an entry that has gone off and not shown up yet.
function holdFrom() {
  const p = etNowStamp(), ts = [];
  (Array.isArray(FD) ? FD : []).forEach(r => { const t = etStamp(r.run_at); if (t) ts.push(t); });
  ((typeof S !== 'undefined' && S.entries) || []).forEach(e => { const t = etStamp(e.run_at); if (t && t <= p) ts.push(t); });
  return ts.sort()[0] || '';
}
function wallet(sm) {
  sm = sm || (S.horses && S.horses.summary) || {};
  const live = { cr: sm['Credits'] || '', pt: sm['Points'] || '', gc: sm['g-Cards'] || '' };
  // Until results and entries have both loaded we can't tell whether a race ran, so a saved figure stays up (it was the
  // live count showing at the very start of a load, before the face-down results were known).
  const k = store.get(WALLET_KEY, null) || {}, ready = S.results != null && S.entries != null;
  if (!ready && k.at && (k.cr || k.pt || k.gc)) return { cr: k.cr || '', pt: k.pt || '', gc: k.gc || '', held: true, at: k.at };
  if (ready && !walletHeld()) { if (live.cr || live.pt || live.gc) store.set(WALLET_KEY, Object.assign({ at: etNowStamp() }, live)); return Object.assign({}, live, { held: false }); }
  // Held: the copy notes the balance each time it reads My Horses (wallet_log, site clock). The last note made before
  // the hold started is a real balance from before that race paid. A saved figure from this browser is the fallback.
  const from = holdFrom(), log = (S.horses && S.horses.wallet_log) || [];
  let hit = null;
  if (from) for (const r of log) { if (Array.isArray(r) && r[0] < from) hit = r; else break; }
  if (hit && !(k.at && k.at < from && k.at > hit[0])) return { cr: hit[1], pt: hit[2], gc: hit[3], held: true, at: hit[0] };
  // A saved figure counts only when we know it was taken before the hold started; an older save with no time could be
  // days out of date, so nothing is shown rather than a wrong number.
  if (k.at && from && k.at < from) return { cr: k.cr || '', pt: k.pt || '', gc: k.gc || '', held: true, at: k.at };
  return { cr: '', pt: '', gc: '', held: true, at: '' };
}
// A g-card or credit count from a site page (auction list, buy form), for showing: the held figure while results are face down.
function shownHave(kind, n) {
  if (!walletHeld()) return n;
  const w = wallet(), v = parseInt(String(kind === 'gc' ? w.gc : kind === 'pt' ? w.pt : w.cr).replace(/[^0-9]/g, ''), 10);
  return isNaN(v) ? null : v;
}

// A first-time starter: no race yet. A debut that is still face down counts as no race, so the filter does
// not change when it runs and give the result away.
function isDebut(h) { const f = face(h), r = f && f.rec ? f.rec.r : int(h.r); return (r || 0) === 0; }

const shortDay = d => { const m = /^(\d{4})-(\d\d)-(\d\d)/.exec(d || ''); return m ? ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][+m[2] - 1] + ' ' + +m[3] : ''; };
/* The day an entry runs, on the site's clock. Exact from a drawn entry's run time, from the day the copy filed for the
   race (run_day, from any read of the race's page, in any window), from this browser's own list, from a day name
   (Tu, Th) or from hours and minutes. The site writes days and weeks rounded ("6d", "1w"), so those come back as
   "~6d" / "~1w" until the race is read (readRaceDays): a rounded figure is never turned into a guessed day. */
const RUNDAY_KEY = 'bc_runday';
let RUNDAY = store.get(RUNDAY_KEY, {}) || {};
const RD_MONS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'];
function runDayOf(txt) {                                    // "Thursday November 26th, 2026 12:50 ET" -> 2026-11-26
  const m = /([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})/.exec(String(txt || '')); if (!m) return '';
  const mo = RD_MONS.indexOf(m[1].toLowerCase()); if (mo < 0) return '';
  return m[3] + '-' + String(mo + 1).padStart(2, '0') + '-' + String(+m[2]).padStart(2, '0');
}
function entDayOf(e) {
  if (!e) return '';
  if (isDate(e.run_at)) return e.run_at.slice(0, 10);
  if (isDate(e.run_day)) return e.run_day.slice(0, 10);
  if (RUNDAY[e.raceid]) return RUNDAY[e.raceid];
  const p = String(e.close_run || '').split('/'), r = (p.length === 2 ? p[1] : p[0]).trim(), now = etNow();
  const m = /^(\d+)\s*([mhdw])$/i.exec(r);
  if (m && /[dw]/i.test(m[2])) return '~' + m[1] + m[2].toLowerCase();
  if (m) { const d = new Date(now); d.setTime(d.getTime() + +m[1] * { m: 6e4, h: 36e5 }[m[2].toLowerCase()]); return ymd(d); }
  const i = DOW.findIndex(x => x.slice(0, 2).toLowerCase() === r.slice(0, 2).toLowerCase());
  if (i >= 0 && r) { const d = new Date(now); d.setDate(d.getDate() + ((i - d.getDay() + 7) % 7)); return ymd(d); }
  return '';
}
// "~1w" -> "~1 WEEK", "~6d" -> "~6 DAYS"
const roughWord = d => { const n = d.slice(1, -1), w = d.slice(-1) === 'w'; return '~' + n + ' ' + (w ? (n === '1' ? 'WEEK' : 'WEEKS') : (n === '1' ? 'DAY' : 'DAYS')); };
// Sort key for entry days: real days first in order, rounded ones after by their size, unknown last.
const dayKey = d => !d ? 'z~' : d[0] === '~' ? 'y' + String(+d.slice(1, -1) * (d.slice(-1) === 'w' ? 7 : 1)).padStart(4, '0') : d;
// Read each race's page once (the server paces the reads and files the day for every window), oldest unknown first.
async function readRaceDays(rids, step) {
  for (const rid of rids) {
    try { const d = await api('/api/race?id=' + encodeURIComponent(rid)); const day = runDayOf(d && d.card && d.card.Run); if (day) { RUNDAY[rid] = day; [S.entries, S.pending].forEach(l => (l || []).forEach(e => { if (String(e.raceid) === String(rid)) e.run_day = day; })); } } catch (e) {}
    if (step) step(rid);
  }
  RUNDAY = Object.fromEntries(Object.entries(RUNDAY).sort((a, b) => a[1] < b[1] ? 1 : -1).slice(0, 600)); store.set(RUNDAY_KEY, RUNDAY);
}
// The races whose day is only rounded, among these horses' entries.
const roughRaces = hs => [...new Set(hs.map(h => entryOf(h.id)).filter(e => e && entDayOf(e)[0] === '~').map(e => e.raceid))];

/* ---------- My account: sire cards by tier and History (Cards, Credits, Points; 30 or 90 days) ---------- */
const ACC_TIERS = { a: '#c9a227', b: '#6b3fa0', c: '#2b5aa8', d: '#1f7a7a', e: '#8a2433', f: '#2e7d32', g: '#55606e' };
const ACC_TABS = [['cards', 'Cards'], ['credits', 'Credits'], ['points', 'Points']];
const ACC = { tiers: null, terr: '', tab: 'cards', days: 30, h: {}, herr: '', busy: false, read: 0, sc: null, scerr: '' };
// The races whose pay must not show yet: face-down results and races of yours past post time with no result in.
// A race row is covered when it names one of them, or when it is dated at or after the earliest of them.
function accHeld() {
  const ids = new Set(), at = [];
  (Array.isArray(FD) ? FD : []).forEach(r => { ids.add(String(r.raceid)); if (r.run_at) at.push(String(r.run_at).slice(0, 16)); });
  if (ranUnseen()) {
    const now = etNow(), p = ymd(now) + ' ' + String(now.getHours()).padStart(2, '0') + ':' + String(now.getMinutes()).padStart(2, '0');
    ((typeof S !== 'undefined' && S.entries) || []).forEach(e => { const m = /^(\d{4}-\d\d-\d\d)(?:\s+(\d\d?):(\d\d))?/.exec(e.run_at || ''); if (!m) return; const t = m[1] + ' ' + String(m[2] || '00').padStart(2, '0') + ':' + (m[3] || '00'); if (t <= p) { ids.add(String(e.raceid)); at.push(t); } });
  }
  const loading = typeof S !== 'undefined' && (S.results == null || S.entries == null);
  return { on: loading || ids.size > 0, ids, since: loading ? '0000' : at.sort()[0] || '' };
}
const accRaceRow = x => /race|award/i.test(x.what);
function accRows(d) {
  const h = accHeld(), rows = (d && d.rows) || [];
  if (!h.on) return { rows, hid: 0, held: false };
  const keep = rows.filter(x => !(accRaceRow(x) && ((x.race && h.ids.has(String(x.race))) || (h.since && x.when >= h.since))));
  return { rows: keep, hid: rows.length - keep.length, held: true };
}
// Tier counts: the G count is your g-cards, and race awards add cards, so while results are covered the last counts
// read before that stay up, the same as the top bar.
function accTiers() {
  const live = ACC.tiers || [], held = accHeld().on;
  if (!held && live.length) { store.set('bc_acctiers', live); return { tiers: live, held: false }; }
  const k = store.get('bc_acctiers', null);
  return { tiers: k && k.length ? k : live.map(t => Object.assign({}, t, { n: null })), held: true };
}
// The sire cards as painted cards: one painting per tier (static/sirecard-<tier>.jpg, made in his ComfyUI),
// a black frame with a white inner line, a gem in the tier's colour with the letter, the count at the foot.
const ACC_GEM = { a: '#f5cf5a', b: '#b58bff', c: '#62a0ff', d: '#38d3c3', e: '#ff6170', f: '#4ddb7d', g: '#c3ccd9' };
function accTierHTML(t, held) {
  const n = t.n == null ? '–' : Number(t.n).toLocaleString('en-US'), k = /^[a-g]$/.test(t.tier) ? t.tier : 'g';
  return `<div class="acc-tc${t.n === 0 ? ' acc-empty' : ''}" style="--tc:${ACC_TIERS[k] || '#55606e'};--gem:${ACC_GEM[k]}"><div class="acc-face" title="${esc(t.name)}: ${n}"><div class="acc-art" style="background-image:url('/static/sirecard-${k}.jpg')"><b class="acc-l">${esc(k.toUpperCase())}</b><span class="acc-n">${n}</span></div></div><span class="acc-tn">${esc(t.name)}${k === 'g' ? ' <small>g-cards</small>' : ''}</span></div>`;
}
const accSign = v => (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toLocaleString('en-US');

// ---------- the user guide: which section explains each place. The ? on the table's rail and on each phone screen
// links there. Keys are the table's places and the phone's screens.
const GUIDE_AT = { table: 'the-table', mat: 'the-table', results: 'results', stable: 'stable', binder: 'binder', top10: 'find-and-yaps',
  races: 'races', sires: 'breeding', auctions: 'auctions', account: 'my-account', find: 'find-and-yaps',
  hall: 'binder', watch: 'binder', today: 'phone', card: 'phone', more: 'phone' };
function guideHref(key, phone) { return '/guide' + (phone ? '?from=m' : '') + '#' + (GUIDE_AT[key] || 'getting-started'); }

// ---------- custom stable lists: lists the player names and fills (homebreds, keepers, to sell...). They live
// in this copy's data folder (lists.json) and are never sent to the site. Shared by the table and the phone.
const LCOL = { teal: '#1D9E75', blue: '#378ADD', purple: '#7F77DD', coral: '#D85A30', pink: '#D4537E', amber: '#BA7517', green: '#639922', gray: '#888780' };
let LISTS = null;                                         // { lists: [{id, name, color, count}], members: {horse: [list ids]}, max, name_max, colors }
async function loadLists() { try { LISTS = await api('/api/lists', undefined, true); } catch (e) {} return LISTS; }
const listById = id => LISTS && LISTS.lists.find(x => x.id === id);
const listsOf = hid => { if (!LISTS) return []; const m = LISTS.members[hid] || []; return LISTS.lists.filter(x => m.includes(x.id)); };
const onList = (hid, lid) => !!(LISTS && (LISTS.members[hid] || []).includes(lid));
// the small dots on a card: one per list, four at most (three and "+N" past four). Nothing when he is on no list.
function listDotsHTML(hid) {
  const l = listsOf(hid); if (!l.length) return '';
  const show = l.length > 4 ? l.slice(0, 3) : l;
  return `<span class="ldots" title="Lists: ${esc(l.map(x => x.name).join(', '))}" aria-label="On ${l.length} list${l.length > 1 ? 's' : ''}: ${esc(l.map(x => x.name).join(', '))}">${show.map(x => `<i style="background:${LCOL[x.color] || LCOL.gray}"></i>`).join('')}${l.length > 4 ? `<b>+${l.length - 3}</b>` : ''}</span>`;
}
const listPillHTML = (x, extra) => `<span class="lpill" style="--lc:${LCOL[x.color] || LCOL.gray}"><i></i>${esc(x.name)}${extra || ''}</span>`;
// every list change goes through here; the answer is the whole new book, and the page redraws what shows lists
async function listCall(path, body) { const r = await api(path, body); LISTS = r; if (typeof UI !== 'undefined' && UI.lists) UI.lists(path, body); return r; }
const listPut = (ids, lid, on) => listCall('/api/lists/put', { ids, list: lid, on: !!on });

// ---------- shared by the table and the phone: how well a race fits a horse, and the day's skips
// The three fit marks. tick: in the money in half or more of 3 or more starts. cross: under a third. dot: fewer than 3 starts, or in between.
function fitMark(a) { if (!a || a[0] < 3) return 'm'; const itm = a[1] + a[2] + a[3]; return 2 * itm >= a[0] ? 'y' : 3 * itm < a[0] ? 'n' : 'm'; }
function fitFor(race, f) {
  const sk = SURFKEY(race.surface), route = isRoute(race.dist), sp = f.split;
  const line = (label, a) => { const mk = fitMark(a); return [mk, label, a ? a.join('-') + (a[0] < 3 ? `, ${a[0]} start${a[0] === 1 ? '' : 's'}` : '') : 'record not read']; };
  const out = [];
  out.push(sk ? line(SURFREC[sk], sp && sp[SURFREC[sk]]) : ['m', 'Surface', 'not listed']);
  out.push(route == null ? ['m', 'Trip', 'not listed'] : line(route ? 'Route' : 'Sprint', sp && sp[route ? 'Routes' : 'Sprint']));
  const a = LEVEL(race.type), b = f.lastRace ? LEVEL(f.lastRace.race) : null;
  out.push(['m', 'Class', !f.lastRace ? (f.raced ? 'last race not read' : 'first start') : a == null || b == null ? 'not compared' : a > b ? 'up from last' : a < b ? 'down from last' : 'same as last']);
  return out;
}
// ---------- Skip for today. The mat's Next horse passes a skipped horse by; the horse itself stays where it is. The
// copy keeps the day's skips (skip.json), so every window of it agrees. Horse numbers only; nothing goes to the site.
const SKIPD = { day: '', ids: new Set() };
const skipToday = id => SKIPD.day === ymd(new Date()) && SKIPD.ids.has(id);
function skipTake(got) { const day = ymd(new Date()); SKIPD.day = day; SKIPD.ids = new Set(got && got.day === day ? got.ids || [] : []); }
async function syncSkip() { try { skipTake(await api('/api/skip', { day: ymd(new Date()) }, true)); } catch (e) {} }
async function skipSet(id, on) {
  const day = ymd(new Date()); if (SKIPD.day !== day) { SKIPD.day = day; SKIPD.ids = new Set(); }
  if (on) SKIPD.ids.add(id); else SKIPD.ids.delete(id);
  try { skipTake(await api('/api/skip', { day, id, on: !!on }, true)); } catch (e) {}
}
