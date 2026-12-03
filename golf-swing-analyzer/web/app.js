'use strict';
// GolfSense web app, Part 2 presentation design (docs/04_presentation_design.md).
// Protocol v1 (docs/03_interfaces.md), plus the StickS3 lifecycle messages: schema-2 swing
// records, {"t":"reject"}, manual recording (docs/09 §5). Zone logic: feedback.js (twin of
// the firmware).

const SVC = 'b1f50001-8d5e-4c2a-9f6b-3a7c2e9d4f10';
const TXC = 'b1f50002-8d5e-4c2a-9f6b-3a7c2e9d4f10';
const RXC = 'b1f50003-8d5e-4c2a-9f6b-3a7c2e9d4f10';
const CLUBS = {
  driver: { label: 'Driver', hth: 1.156 - 0.09, lever: 0.143 },
  '7iron': { label: '7-iron', hth: 0.940 - 0.09, lever: 0.131 },
  wedge: { label: 'Wedge', hth: 0.902 - 0.09, lever: 0.138 },
  putter: { label: 'Putter', hth: 0.864 - 0.09, lever: 0.65 },
};
const MPH = 0.44704;
const FB = window.GSFeedback;
const TEST = new URLSearchParams(location.search).has('test');

const $ = (id) => document.getElementById(id);
const state = {
  connected: false, demo: false, device: null, rx: null, source: null,
  club: 'driver', mode: 'full', status: null,
  session: null, viewSession: null, tab: 'now',
  all: [], byKey: new Map(), zones: {},
  fbMode: 'every', zoneMode: 'auto',
  setCount: 0, detailsShown: false, pending: null,  // feedback-mode state (Now view)
  raw: null, demoTimer: null,
  rejects: [], lastReject: null, recUntil: 0,  // StickS3 lifecycle (docs/09 §5)
  traceWait: new Map(), demoTraces: null,     // 3D view (docs/09 step F)
};

// ------------------------------------------------------------------ storage
let db = null;
function dbOpen() {
  return new Promise((resolve) => {
    if (TEST) return resolve(false);
    try {
      const rq = indexedDB.open('golfsense', 1);
      rq.onupgradeneeded = () => {
        const s = rq.result.createObjectStore('swings', { keyPath: 'key' });
        s.createIndex('session', 'session');
      };
      rq.onsuccess = () => { db = rq.result; resolve(true); };
      rq.onerror = () => resolve(false);
    } catch (e) { resolve(false); }
  });
}
function dbAll() {
  return new Promise((resolve) => {
    if (!db) return resolve([]);
    try {
      const rq = db.transaction('swings').objectStore('swings').getAll();
      rq.onsuccess = () => resolve(rq.result || []);
      rq.onerror = () => resolve([]);
    } catch (e) { resolve([]); }
  });
}
function dbPut(item) {
  if (!db) return;
  try {
    const { v, ...stored } = item;  // verdicts are derived, not stored
    db.transaction('swings', 'readwrite').objectStore('swings').put(stored);
  } catch (e) { /* memory only */ }
}
function dbDelete(keys) {
  if (!db) return;
  try {
    const st = db.transaction('swings', 'readwrite').objectStore('swings');
    keys.forEach((k) => st.delete(k));
  } catch (e) { /* ignore */ }
}
function lsGet(k, d) { try { return localStorage.getItem(k) ?? d; } catch (e) { return d; } }
function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* ignore */ } }

function newSession(id) {
  state.session = id || 's-' + Date.now();
  lsSet('gs.session', state.session);
  state.viewSession = state.session;
  state.setCount = 0;
}

// ------------------------------------------------------------------ zones & ingest
const tOf = (s) => (s.ts ? s.ts * 1000 : s.received);
const chrono = (a, b) => tOf(a) - tOf(b) || a.id - b.id;

// Zones per club, as on the sensor: putts on any club share the putter's zones.
// Schema 2 (StickS3): partial swings are recorded but kept out of zones and statistics.
function counted(rec) { return rec.cls !== 'partial_swing'; }
const REJECT = { aborted: 'Aborted swing', handling: 'Not a swing', timeout: 'Timed out', uncertain: 'Unclear motion',
  no_motion: 'No motion' };
function zoneKey(rec) { return FB.kindOf(rec) === 'putt' ? 'putter' : rec.club; }
function zoneFor(key) {
  if (!state.zones[key]) state.zones[key] = FB.initState(key === 'putter' ? 'putt' : 'full');
  return state.zones[key];
}
// Judge a swing with the club's current zones, then let the zones adapt (UX-2, UX-3).
// The sensor's verdict (rec.zone, judged on the recorded values) wins, so phone and
// device always show the same result (UX-11); its widths are used for display.
function judgeItem(item) {
  const z = zoneFor(zoneKey(item));
  if (!counted(item)) {  // partial swing: no verdict, the zones do not learn from it
    item.v = { inZone: false, tempoIn: false, faceIn: false, cue: null, text: 'Partial swing', short: 'Partial swing',
      partial: true, tw: z.tempoW, fw: z.faceW, kind: z.kind };
    return;
  }
  if (item.zone) {
    z.tempoW = item.zone.tw;
    z.faceW = item.zone.fw;
  }
  const v = FB.judge(z, item.tempo.ratio, item.face.angle_deg, item.impact);
  if (item.zone && FB.CUES[item.zone.cue]) {
    v.inZone = !!item.zone.in;
    v.cue = item.zone.cue;
    v.text = FB.CUES[v.cue];
    v.short = FB.CUES_SHORT[v.cue];
  }
  item.v = { ...v, tw: z.tempoW, fw: z.faceW, kind: z.kind };
  if (state.zoneMode === 'auto') FB.update(z, v);
}
function recomputeZones() {
  state.zones = {};
  state.all.sort(chrono).forEach(judgeItem);
}

function ingest(rec, source, opts = {}) {
  const key = `${source}:${rec.id}`;
  if (state.byKey.has(key)) return null;
  const item = { ...rec, key, source, session: opts.session || rec.session || state.session, received: Date.now() };
  if (state.traceWait.has(key)) { item.trace = state.traceWait.get(key); state.traceWait.delete(key); }
  judgeItem(item);
  state.all.push(item);
  state.byKey.set(key, item);
  if (!opts.noStore) dbPut(item);
  if (opts.live) onNewSwing(item);
  return item;
}

// Feedback modes (section 4.3): decide what the Now view reveals for a new swing.
function onNewSwing(item) {
  if (item.club && CLUBS[item.club] && item.club !== state.club) setClub(item.club, false);
  state.lastReject = null;
  if (item.end === 'manual') state.recUntil = 0;
  if (!counted(item)) {  // partial swing: shown, not counted (the sensor drops its question too)
    state.pending = null;
    if (state.viewSession === state.session) render();
    return;
  }
  state.detailsShown = false;
  if (state.fbMode === 'learning') state.setCount++;
  state.pending = state.fbMode === 'self' ? item : null;
  if (state.viewSession === state.session) render();
}
function answerFeel(feel, fromSensor) {
  const it = state.pending;
  if (!it) return;
  it.feel = feel;
  it.feelMatch = (feel === 'good') === it.v.inZone;
  dbPut(it);
  state.pending = null;
  // the sensor asks the same question on its screen: close it there too
  if (!fromSensor && state.connected && it.source === state.source) send({ c: 'feel', id: it.id, feel });
  render();
}
// The golfer answered on the sensor ({"t":"feel"}).
function onSensorFeel(m) {
  const it = state.byKey.get(`${state.source || 'sensor'}:${m.id}`);
  if (!it) return;
  if (state.pending === it) { answerFeel(m.feel, true); return; }
  it.feel = m.feel;
  it.feelMatch = (m.feel === 'good') === it.v.inZone;
  dbPut(it);
  render();
}
// Feedback and zone modes live on the sensor too (its screen gives the feedback).
function sendModes() {
  if (state.connected) send({ c: 'set', fb: state.fbMode, zone: state.zoneMode });
}

// counted swings (zones, statistics, charts); sessionAll: every recorded swing (table, CSV)
function sessionSwings(sid) { return state.all.filter((s) => s.session === sid && counted(s)).sort(chrono); }
function sessionAll(sid) { return state.all.filter((s) => s.session === sid).sort(chrono); }
function sessions() {
  const m = new Map();
  for (const s of state.all) {
    const e = m.get(s.session) || { id: s.session, first: tOf(s), n: 0 };
    e.first = Math.min(e.first, tOf(s));
    e.n++;
    m.set(s.session, e);
  }
  if (!m.has(state.session)) m.set(state.session, { id: state.session, first: Date.now(), n: 0 });
  return [...m.values()].sort((a, b) => a.first - b.first);
}

// ------------------------------------------------------------------ bluetooth
let writeChain = Promise.resolve();
function send(obj) {
  if (!state.rx) return Promise.resolve();
  const data = new TextEncoder().encode(JSON.stringify(obj));
  writeChain = writeChain
    .then(() => state.rx.writeValueWithResponse(data))
    .catch((e) => log('write failed: ' + e.message));
  return writeChain;
}
const partial = new Map();
function onNotify(ev) {
  const dv = ev.target.value;
  if (dv.byteLength < 4) return;
  const id = dv.getUint8(0), type = dv.getUint8(1), c = dv.getUint16(2, true);
  const idx = c & 0x7fff, last = (c & 0x8000) !== 0;
  const part = new Uint8Array(dv.buffer.slice(dv.byteOffset + 4, dv.byteOffset + dv.byteLength));
  let m = partial.get(id);
  if (idx === 0) { m = { type, parts: [], next: 0 }; partial.set(id, m); }
  if (!m || idx !== m.next) { partial.delete(id); return; }
  m.parts.push(part);
  m.next++;
  if (!last) return;
  partial.delete(id);
  const total = new Uint8Array(m.parts.reduce((n, p) => n + p.length, 0));
  let off = 0;
  for (const p of m.parts) { total.set(p, off); off += p.length; }
  if (m.type === 1) {
    try { handleMessage(JSON.parse(new TextDecoder().decode(total))); }
    catch (e) { log('bad message: ' + e.message); }
  } else handleBinary(total);
}
async function connect() {
  if (!navigator.bluetooth) { $('btNotice').hidden = false; return; }
  stopDemo();
  try {
    const dev = await navigator.bluetooth.requestDevice({ filters: [{ namePrefix: 'GolfSense' }], optionalServices: [SVC] });
    dev.addEventListener('gattserverdisconnected', onDisconnected);
    setConn('Connecting…', false);
    const server = await dev.gatt.connect();
    const svc = await server.getPrimaryService(SVC);
    const tx = await svc.getCharacteristic(TXC);
    state.rx = await svc.getCharacteristic(RXC);
    await tx.startNotifications();
    tx.addEventListener('characteristicvaluechanged', onNotify);
    state.device = dev;
    state.source = dev.name || 'sensor';
    state.connected = true;
    setConn(`Connected · ${state.source}`, true);
    updateButtons();
    await send({ c: 'time', epoch: Math.floor(Date.now() / 1000) });
    await send({ c: 'set', fb: state.fbMode, zone: state.zoneMode });  // replies with a status
    syncFromDevice();
  } catch (e) {
    if (e.name !== 'NotFoundError') log('connect failed: ' + e.message);
    setConn('Not connected', false);
  }
}
function onDisconnected() {
  state.connected = false;
  state.rx = null;
  setConn('Disconnected', false);
  updateButtons();
}
function syncFromDevice() {
  const mine = state.all.filter((s) => s.source === state.source).map((s) => s.id);
  send({ c: 'sync', after: mine.length ? Math.max(...mine) : 0 });
}
function handleMessage(m) {
  switch (m.t) {
    case 'hello': state.hello = m; log(`sensor ${m.name}, firmware ${m.fw}, ${m.imu} at ${m.odr} Hz, ${m.mount}`); break;
    case 'status':
      state.status = m;
      setClub(m.club, false);
      setMode(m.mode, false);
      setConn(`Connected · ${state.source}${m.batt >= 0 ? ` · ${m.batt}%` : ''}`, true);
      $('calState').textContent = m.state === 'calib' ? 'Calibrating… hold still'
        : m.mount_cal ? 'Calibrated for this club' : 'Not calibrated: using the nominal 60° mount';
      renderSpeedCal();
      break;
    case 'swing': ingest(m, state.source || 'sensor', { live: true }); break;
    case 'reject': onReject(m); break;
    case 'trace': onTrace(m); break;
    case 'feel': onSensorFeel(m); break;
    case 'raw_begin': state.raw = m; break;
    case 'raw_end': break;
    case 'log':
      log(m.msg);
      if (/calibrat/.test(m.msg)) $('calState').textContent = m.msg;
      break;
    default: log('unknown message ' + m.t);
  }
}
// A motion that was not a swing (docs/09 §5 A): kept in memory for this visit, never stored.
// Shown like the sensor shows it: handling the club does not hide the last swing.
function onReject(m) {
  const r = { ...m, source: state.source || 'sensor', received: Date.now(), session: state.session };
  state.rejects.push(r);
  if (state.rejects.length > 50) state.rejects.shift();
  log(`no swing: ${REJECT[m.cls] || m.cls}${m.cls_reason ? ` (${m.cls_reason})` : ''}`);
  const manual = m.end === 'manual';
  if (manual) state.recUntil = 0;
  const shown = sessionAll(state.session).length > 0;
  if (manual || (!state.pending && (!shown || !['handling', 'no_motion'].includes(m.cls)))) state.lastReject = r;
  if (state.viewSession === state.session) render();
}
// The club trace for the 3D view (docs/09 step F): sent right after its swing, same id.
// Kept with the swing (in IndexedDB); the sensor does not store it, so synced history has none.
function onTrace(m) {
  const key = `${state.source || 'sensor'}:${m.id}`;
  const tr = { t0: m.t0, dt: m.dt, n: m.n, q: m.q };
  const item = state.byKey.get(key);
  if (!item) { state.traceWait.set(key, tr); return; }
  item.trace = tr;
  dbPut(item);
  if (state.viewSession === state.session) render();
}
function startRecording(secs) {
  send({ c: 'rec', s: secs });
  state.recUntil = Date.now() + secs * 1000 + 1500;
  setTimeout(render, secs * 1000 + 1600);
  render();
}
function handleBinary(bytes) {
  // raw swing window (docs/03 §3.1): the brief's CSV (raw counts, device time, clip flags)
  // plus a metadata JSON, built by raw_export.js
  const meta = state.raw;
  if (!meta) return;
  const reject = meta.kind === 'reject';
  const swing = reject ? state.rejects.find((r) => r.source === state.source && r.id === meta.rid) || null
    : state.all.find((s) => s.source === state.source && s.id === meta.id) || null;
  const out = GSRawExport.build(meta, bytes, { session: swing ? swing.session : state.session, swing,
    hello: state.hello || null, received: new Date() });
  const name = reject ? `reject_${meta.rid}` : meta.id;
  download(`golfsense_raw_${name}.csv`, out.csv);
  download(`golfsense_raw_${name}.json`, out.json, 'application/json');
  if (!(Array.isArray(meta.gaps) && !(meta.gaps_more > 0))) log(`raw ${name}: no complete gap list from the sensor`);
  state.raw = null;
}

// ------------------------------------------------------------------ demo
function clearDemo() {
  const gone = state.all.filter((s) => String(s.source).startsWith('demo'));
  dbDelete(gone.map((s) => s.key));
  state.all = state.all.filter((s) => !String(s.source).startsWith('demo'));
  state.byKey = new Map(state.all.map((s) => [s.key, s]));
}
function loadHistory(hist, opts = {}) {
  const past = hist.sessions.slice(0, -1).map((s) => s.id);
  hist.swings.filter((r) => past.includes(r.session))
    .forEach((r) => ingest(r, 'demo', { session: r.session, noStore: opts.noStore }));
  recomputeZones();
  return hist.sessions[hist.sessions.length - 1];
}
async function startDemo() {
  stopDemo();
  let hist;
  try { hist = await (await fetch('demo_history.json')).json(); }
  catch (e) { log('demo data not found'); return; }
  if (!state.demoTraces) {
    try { state.demoTraces = await (await fetch('demo_traces.json')).json(); }
    catch (e) { log('demo 3D traces not found'); }
  }
  clearDemo();
  state.demo = true;
  state.source = 'demo';
  const live = loadHistory(hist);
  newSession(live.id);
  setConn('Demo: simulated golfer', false, true);
  log(`demo: 7 past sessions loaded; replaying session 8 (${hist.swings.filter((r) => r.session === live.id).length} swings)`);
  const queue = hist.swings.filter((r) => r.session === live.id);
  let i = 0;
  const next = () => {
    if (i >= queue.length) { log('demo finished'); return; }
    const r = { ...queue[i++] };
    const pool = state.demoTraces && state.demoTraces[r.club === 'putter' ? 'putt' : 'full'];
    if (pool && pool.length) r.trace = pool[r.id % pool.length];  // simulated, like the demo swing
    ingest(r, 'demo', { session: live.id, live: true });
    state.demoTimer = setTimeout(next, state.fbMode === 'self' ? 2500 : 900);
  };
  next();
}
function stopDemo() {
  if (state.demoTimer) clearTimeout(state.demoTimer);
  state.demoTimer = null;
  state.demo = false;
}

// ------------------------------------------------------------------ controls
function setClub(club, sendIt) {
  if (!CLUBS[club]) return;
  state.club = club;
  ['selClub', 'selClubS', 'selClubP'].forEach((id) => { $(id).value = club; });
  if (club === 'putter') setMode('putt', false);
  else if (state.mode === 'putt' && !(state.status && state.status.mode === 'putt')) setMode('full', false);
  if (sendIt && state.connected) send({ c: 'set', club });
  render();
}
function setMode(mode, sendIt) {
  if (mode !== 'full' && mode !== 'putt') return;
  state.mode = mode;
  document.querySelectorAll('.seg button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.mode === mode)));
  if (sendIt && state.connected) send({ c: 'set', mode });
  render();
}
function setConn(text, on, demo) {
  $('connText').textContent = text;
  $('conn').className = 'chip' + (on ? ' on' : '') + (demo ? ' demo' : '');
}
function updateButtons() {
  const c = state.connected;
  ['btnSync', 'btnRaw', 'btnRawLast', 'btnRec', 'btnCal1', 'btnCal2'].forEach((id) => { $(id).disabled = !c; });
  $('btnConnect').textContent = c ? 'Disconnect' : 'Connect sensor';
  renderSpeedCal();
}
function showTab(tab) {
  state.tab = tab;
  for (const t of ['now', 'session', 'progress', 'setup']) {
    $('t-' + t).setAttribute('aria-selected', String(t === tab));
    $('tab-' + t).hidden = t !== tab;
  }
  render();
}

// ------------------------------------------------------------------ helpers
function mean(a) { return a.length ? a.reduce((s, x) => s + x, 0) / a.length : NaN; }
function sd(a) {
  if (a.length < 2) return NaN;
  const m = mean(a);
  return Math.sqrt(a.reduce((s, x) => s + (x - m) ** 2, 0) / (a.length - 1));
}
function fmt(x, d) { return Number.isFinite(x) ? x.toFixed(d) : '–'; }
function faceText(deg) {
  if (!Number.isFinite(deg)) return '–';
  if (Math.abs(deg) < 0.5) return 'square';
  return `${Math.abs(deg).toFixed(1)}° ${deg > 0 ? 'open' : 'closed'}`;
}
function timeText(s) { return new Date(tOf(s)).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }); }
function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
function download(name, text, type = 'text/csv') {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = name;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
}
function log(msg) { $('log').textContent = `${new Date().toLocaleTimeString()}  ${msg}\n` + $('log').textContent; }
const ICON = {
  good: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="7" fill="var(--good)"/><path d="M4.5 8.2l2.2 2.2 4.8-4.8" stroke="#fff" stroke-width="1.8" fill="none" stroke-linecap="round"/></svg>',
  warning: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 1.5l7 12.5H1z" fill="var(--warning)"/><path d="M8 6v4" stroke="#0b0b0b" stroke-width="1.6" stroke-linecap="round"/><circle cx="8" cy="12" r="0.9" fill="#0b0b0b"/></svg>',
  critical: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="7" fill="var(--critical)"/><path d="M5.5 5.5l5 5m0-5l-5 5" stroke="#fff" stroke-width="1.8" stroke-linecap="round"/></svg>',
  neutral: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="4" fill="var(--muted)"/></svg>',
};
const CONF = { high: ['good', 'High'], medium: ['warning', 'Medium'], low: ['critical', 'Low: sensor limit'] };
function stats(list) {
  const hit = list.filter((s) => s.v.inZone).length;
  let streak = 0, best = 0;
  for (const s of list) { streak = s.v.inZone ? streak + 1 : 0; best = Math.max(best, streak); }
  const imp = list.filter((s) => s.impact);
  const feel = list.filter((s) => s.feel);
  return {
    n: list.length, hit, hitPct: list.length ? (100 * hit) / list.length : NaN, best,
    tMean: mean(list.map((s) => s.tempo.ratio)), tSd: sd(list.map((s) => s.tempo.ratio)),
    fMean: mean(imp.map((s) => s.face.angle_deg)), fSd: sd(imp.map((s) => s.face.angle_deg)),
    vMean: mean(imp.map((s) => s.speed.head_mph)), vSd: sd(imp.map((s) => s.speed.head_mph)),
    feelN: feel.length, feelPct: feel.length ? (100 * feel.filter((s) => s.feelMatch).length) / feel.length : NaN,
  };
}

// ------------------------------------------------------------------ charts
const tip = $('tip');
function showTip(ev, html) {
  tip.innerHTML = html;
  tip.hidden = false;
  tip.style.left = Math.min(ev.clientX + 12, window.innerWidth - tip.offsetWidth - 8) + 'px';
  tip.style.top = (ev.clientY - tip.offsetHeight - 10) + 'px';
}
function hideTip() { tip.hidden = true; }
function niceStep(span) {
  const raw = span / 4;
  const p = Math.pow(10, Math.floor(Math.log10(raw)));
  const f = raw / p;
  return (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * p;
}
// Single-series dot-and-line chart (no legend: the card title names it).
function lineChart(el, pts, o) {
  if (!pts.length) { el.innerHTML = `<div class="empty">${o.empty}</div>`; return; }
  const W = Math.max(280, el.clientWidth || 600), H = 206;
  const m = { l: 40, r: 44, t: 10, b: 42 };
  const ys = pts.map((p) => p.y);
  let lo = Math.min(...ys), hi = Math.max(...ys);
  if (o.band) { lo = Math.min(lo, o.band[0]); hi = Math.max(hi, o.band[1]); }
  if (o.zero) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
  if (o.floor !== undefined) lo = Math.min(lo, o.floor);
  const pad = (hi - lo) * 0.15 || Math.max(1, Math.abs(hi) * 0.1);
  lo -= pad; hi += pad;
  if (o.floor !== undefined) lo = Math.max(lo, o.floor);
  if (o.ceil !== undefined) hi = Math.min(hi, o.ceil);
  const step = niceStep(hi - lo);
  lo = Math.floor(lo / step) * step;
  hi = Math.ceil(hi / step) * step;
  const n = pts.length;
  const X = (i) => m.l + (n === 1 ? (W - m.l - m.r) / 2 : (i / (n - 1)) * (W - m.l - m.r));
  const Y = (v) => m.t + (1 - (v - lo) / (hi - lo)) * (H - m.t - m.b);
  const dec = step < 0.1 ? 2 : step < 1 ? 1 : 0;
  let s = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(o.aria)}">`;
  for (let v = lo; v <= hi + step / 2; v += step) {
    const y = Y(v).toFixed(1);
    s += `<line x1="${m.l}" x2="${W - m.r}" y1="${y}" y2="${y}" stroke="var(--grid)" stroke-width="1"/>`;
    s += `<text x="${m.l - 6}" y="${y}" dy="0.32em" text-anchor="end" font-size="11" fill="var(--ink-2)" style="font-variant-numeric:tabular-nums">${v.toFixed(dec)}</text>`;
  }
  if (o.band) {
    s += `<rect x="${m.l}" width="${W - m.l - m.r}" y="${Y(o.band[1]).toFixed(1)}" height="${(Y(o.band[0]) - Y(o.band[1])).toFixed(1)}" fill="var(--band)"/>`;
    s += `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(o.target).toFixed(1)}" y2="${Y(o.target).toFixed(1)}" stroke="var(--axis)" stroke-width="1"/>`;
  }
  if (o.zero) s += `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(0).toFixed(1)}" y2="${Y(0).toFixed(1)}" stroke="var(--axis)" stroke-width="1"/>`;
  const every = Math.max(1, Math.ceil(n / 8));
  pts.forEach((p, i) => {
    if (i % every === 0 || i === n - 1)
      s += `<text x="${X(i).toFixed(1)}" y="${H - 24}" text-anchor="middle" font-size="11" fill="var(--ink-2)">${p.n}</text>`;
  });
  if (n > 1) {
    const d = pts.map((p, i) => `${i ? 'L' : 'M'}${X(i).toFixed(1)},${Y(p.y).toFixed(1)}`).join('');
    s += `<path d="${d}" fill="none" stroke="var(--series)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
  }
  pts.forEach((p, i) => {
    s += `<circle cx="${X(i).toFixed(1)}" cy="${Y(p.y).toFixed(1)}" r="4.5" fill="${p.hollow ? 'var(--surface)' : 'var(--series)'}" stroke="var(--surface)" stroke-width="2"/>`;
    if (p.hollow) s += `<circle cx="${X(i).toFixed(1)}" cy="${Y(p.y).toFixed(1)}" r="3.5" fill="none" stroke="var(--series)" stroke-width="2"/>`;
  });
  const lp = pts[n - 1];
  s += `<text x="${(X(n - 1) + 9).toFixed(1)}" y="${Y(lp.y).toFixed(1)}" dy="0.32em" font-size="12" font-weight="600" fill="var(--ink-2)">${lp.y.toFixed(o.dec)}</text>`;
  pts.forEach((p, i) => { s += `<circle class="hit" data-i="${i}" cx="${X(i).toFixed(1)}" cy="${Y(p.y).toFixed(1)}" r="13" fill="transparent"/>`; });
  s += `<text x="${((m.l + W - m.r) / 2).toFixed(1)}" y="${H - 5}" text-anchor="middle" font-size="11" fill="var(--ink-2)">${esc(o.axisTitle)}</text></svg>`;
  el.innerHTML = s;
  el.querySelectorAll('.hit').forEach((c) => {
    const p = pts[+c.dataset.i];
    c.addEventListener('pointerenter', (ev) => showTip(ev, p.tip));
    c.addEventListener('pointermove', (ev) => showTip(ev, p.tip));
    c.addEventListener('pointerleave', hideTip);
  });
}
// Zone gauge: shaded zone, the previous swings as small dots, this swing as a big dot.
function zoneGauge(el, g) {
  const W = Math.max(260, el.clientWidth || 500), H = 46, l = 12, r = 12, y = 22;
  const X = (v) => l + ((Math.min(g.max, Math.max(g.min, v)) - g.min) / (g.max - g.min)) * (W - l - r);
  let s = `<div class="gtitle"><span>${g.title}</span><span>zone ${g.zoneText}</span></div>`;
  s += `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(g.aria)}">`;
  s += `<line x1="${l}" x2="${W - r}" y1="${y}" y2="${y}" stroke="var(--axis)" stroke-width="1"/>`;
  s += `<rect x="${X(g.target - g.w).toFixed(1)}" y="${y - 11}" width="${(X(g.target + g.w) - X(g.target - g.w)).toFixed(1)}" height="22" rx="4" fill="var(--band)"/>`;
  s += `<line x1="${X(g.target).toFixed(1)}" x2="${X(g.target).toFixed(1)}" y1="${y - 11}" y2="${y + 11}" stroke="var(--axis)" stroke-width="1"/>`;
  for (const h of g.history) s += `<circle cx="${X(h).toFixed(1)}" cy="${y}" r="4" fill="var(--muted)" stroke="var(--surface)" stroke-width="2"/>`;
  if (Number.isFinite(g.value)) s += `<circle cx="${X(g.value).toFixed(1)}" cy="${y}" r="7.5" fill="var(--series)" stroke="var(--surface)" stroke-width="2"/>`;
  s += `<text x="${l}" y="${H - 1}" font-size="11" fill="var(--ink-2)">${g.leftLabel}</text>`;
  s += `<text x="${X(g.target).toFixed(1)}" y="${H - 1}" font-size="11" text-anchor="middle" fill="var(--ink-2)">${g.midLabel}</text>`;
  s += `<text x="${W - r}" y="${H - 1}" font-size="11" text-anchor="end" fill="var(--ink-2)">${g.rightLabel}</text></svg>`;
  el.innerHTML = s;
}
function dots(list, n) {
  const last = list.slice(-n);
  let s = `<svg width="${n * 18}" height="18" viewBox="0 0 ${n * 18} 18" aria-hidden="true">`;
  last.forEach((it, i) => {
    s += it.v.inZone
      ? `<circle cx="${9 + i * 18}" cy="9" r="6.5" fill="var(--good)"/>`
      : `<circle cx="${9 + i * 18}" cy="9" r="5.5" fill="none" stroke="var(--muted)" stroke-width="2"/>`;
  });
  for (let i = last.length; i < n; i++) s += `<circle cx="${9 + i * 18}" cy="9" r="2" fill="var(--grid)"/>`;
  return s + '</svg>';
}

// ------------------------------------------------------------------ render
function render() {
  renderNow();
  if (state.tab === 'session') renderSession();
  if (state.tab === 'progress') renderProgress();
  if (state.tab === 'setup') renderSetup();
}

function setBanner(kind, text, sub) {
  const b = $('banner');
  b.className = 'banner ' + kind;
  b.innerHTML = `${ICON[kind] || ICON.neutral}<span>${esc(text)}${sub ? `<span class="sub2">${esc(sub)}</span>` : ''}</span>`;
}

function renderNow() {
  const view = sessionSwings(state.session);
  const last = view[view.length - 1];
  const all = sessionAll(state.session);
  const latest = all[all.length - 1];  // may be a partial swing (not counted)
  const same = last ? view.filter((s) => s.club === last.club) : [];
  const mode = state.fbMode;
  const pending = state.pending && state.pending === last;
  $('prompt').hidden = !pending;
  $('setSummary').hidden = true;
  $('btnDetails').hidden = true;
  let showBody = !!last;
  let partialShown = false;

  const rj = state.lastReject;
  if (Date.now() < state.recUntil) {
    setBanner('neutral', 'Recording: swing or move now', 'The sensor keeps 1.5 s before the button too');
    showBody = false;
  } else if (rj && !pending) {
    setBanner('warning', `No swing: ${REJECT[rj.cls] || rj.cls}`, rj.cls_reason || '');
    showBody = false;
  } else if (latest && !counted(latest) && !pending) {
    partialShown = true;
    setBanner('neutral', mode === 'learning' ? 'Partial swing' : `Partial swing · tempo ${latest.tempo.ratio.toFixed(1)} : 1`,
      'Not counted in zones or statistics');
    showBody = false;
  } else if (!last) {
    setBanner('neutral', state.connected ? 'Ready: address the ball and swing' : 'Connect the sensor, or press Demo');
  } else if (pending) {
    setBanner('neutral', 'How did that feel?', 'Answer first, then see the result');
    showBody = false;
  } else if (mode === 'learning' && state.setCount === 0) {
    setBanner('neutral', 'Learning mode: summary after 5 swings', 'Swing and feel; no numbers in between');
    showBody = false;
  } else if (mode === 'learning') {
    const k = ((state.setCount - 1) % 5) + 1;
    if (k < 5) {
      setBanner('neutral', `Swing ${k} of 5 recorded`, 'Feel the swing; the summary comes after 5');
      showBody = state.detailsShown;
    } else {
      const set = same.slice(-5);
      const st = stats(set);
      setBanner(st.hit >= 3 ? 'good' : 'warning', `Set done: ${st.hit} of 5 in the zone`,
        st.hit >= 3 ? 'Keep that rhythm' : mostCommonCue(set));
      $('setSummary').hidden = false;
      $('setTiles').innerHTML = tile('Tempo', `${fmt(st.tMean, 2)} ± ${fmt(st.tSd, 2)}`, 'target ' + (last.v.kind === 'putt' ? '2' : '3') + ' : 1')
        + tile('Face', `${fmt(st.fMean, 1)}° ± ${fmt(st.fSd, 1)}°`, '+ open / − closed')
        + (last.club === 'putter' ? '' : tile('Speed', `${fmt(st.vMean, 0)} ± ${fmt(st.vSd, 1)}`, 'mph'));
      showBody = state.detailsShown;
    }
    $('btnDetails').hidden = state.detailsShown;
  } else {
    const sub = !last.impact ? 'Practice swing: tempo only'
      : last.quality.conf === 'low' ? 'Speed and face less certain (sensor limit)' : '';
    const feelSub = last.feel ? (last.feelMatch ? 'Your feel matched the result' : 'Your feel and the result differ') : '';
    setBanner(last.v.inZone ? 'good' : 'warning', last.v.text, [feelSub, sub].filter(Boolean).join(' · '));
  }

  $('nowBody').hidden = !showBody;
  if (last && showBody) {
    const putt = last.v.kind === 'putt';
    const T = putt ? 2 : 3;
    const prev = same.slice(-11, -1);
    $('heroRatio').textContent = last.tempo.ratio.toFixed(1);
    const follow = last.m && last.m.follow_s ? last.m.follow_s.v : undefined;  // schema 2
    $('heroTimes').textContent = `back ${last.tempo.back_s.toFixed(2)} s · down ${last.tempo.down_s.toFixed(2)} s`
      + (follow === undefined ? '' : ` · follow ${follow === null ? 'unavailable' : follow.toFixed(2) + ' s'}`);
    $('heroTarget').textContent = `target ${T} : 1`;
    const tw = last.v.tw, fw = last.v.fw;
    const tSpan = putt ? 0.45 : 0.7;
    zoneGauge($('gTempo'), {
      title: 'Tempo', zoneText: `${(T - tw).toFixed(2)}–${(T + tw).toFixed(2)}`, aria: 'Tempo against its zone',
      value: last.tempo.ratio, history: prev.map((s) => s.tempo.ratio), target: T, w: tw,
      min: T - tSpan, max: T + tSpan, leftLabel: 'rushed', midLabel: `${T} : 1`, rightLabel: 'slow',
    });
    const fSpan = putt ? 4 : 9;
    $('gFace').hidden = !last.impact;
    if (last.impact) zoneGauge($('gFace'), {
      title: `Face ${faceText(last.face.angle_deg)}`, zoneText: `±${fw.toFixed(1)}°`, aria: 'Face angle against its zone',
      value: last.face.angle_deg, history: prev.filter((s) => s.impact).map((s) => s.face.angle_deg), target: 0, w: fw,
      min: -fSpan, max: fSpan, leftLabel: 'closed', midLabel: 'square', rightLabel: 'open',
    });
    $('fSpeedBox').hidden = putt;
    $('fSpeed').textContent = last.impact ? Math.round(last.speed.head_mph) + ' mph' : '–';
    $('fLen').textContent = Math.round(last.backswing_deg) + '°';
    const [k, t] = CONF[last.quality.conf] || CONF.medium;
    $('fConf').innerHTML = ICON[k] + t;
  }
  render3d(partialShown ? latest : showBody ? last : null);
  // set strip: hidden while the learning set is running (no per-swing results)
  const hideStrip = !last || pending ||
    (mode === 'learning' && (state.setCount === 0 || ((state.setCount - 1) % 5) + 1 < 5) && !state.detailsShown);
  $('setStrip').hidden = hideStrip;
  if (!hideStrip) {
    const last10 = same.slice(-10);
    const hit = last10.filter((s) => s.v.inZone).length;
    let streak = 0;
    for (let i = same.length - 1; i >= 0 && same[i].v.inZone; i--) streak++;
    $('setStrip').innerHTML = `${dots(same, 10)}<span><b>${hit} of last ${last10.length}</b> in the zone${streak >= 2 ? ` · streak ${streak}` : ''}</span>`;
  }
}
// "Swing in 3D" card under the result (docs/09 step F): only while that swing's result is shown.
let view3d = null;
function render3d(item) {
  $('swing3dCard').hidden = !item;
  if (!item) return;
  if (!view3d) view3d = GSSwing3D.create($('swing3d'), {
    note: 'Orientation only: your hands are drawn still, so this shows the swing plane, how far the club turned '
      + 'and where the face pointed, not the real path of the clubhead.',
  });
  if (!item.trace) {
    view3d.empty('No 3D data for this swing. The sensor sends it with each new swing (firmware from '
      + '2026-12-03); swings from its history do not have it.');
    return;
  }
  view3d.show({ trace: item.trace, ev: traceEvents(item), hth: (CLUBS[item.club] || CLUBS.driver).hth, key: item.key });
}
// Events on the trace's time base: the schema-2 record's (window time), or the demo trace's own.
function traceEvents(item) {
  const d = item.trace.ev;
  if (d) return { top: d.top, end: d.impact, endKind: item.impact === false ? 'passing address' : 'impact' };
  const ev = item.ev || {};
  const t = (k) => (ev[k] && ev[k].t != null ? ev[k].t : null);
  const end = t('contact') != null ? t('contact') : t('passage');
  return { top: t('top') != null ? t('top') : item.trace.t0, end,
    endKind: t('contact') != null ? 'impact' : end != null ? 'passing address' : null };
}
function tile(label, value, note) {
  return `<div class="tile"><div class="label">${label}</div><div class="value">${value}</div><div class="note">${note}</div></div>`;
}
function mostCommonCue(list) {
  const c = {};
  list.filter((s) => !s.v.inZone).forEach((s) => { c[s.v.cue] = (c[s.v.cue] || 0) + 1; });
  const top = Object.entries(c).sort((a, b) => b[1] - a[1])[0];
  return top ? 'Next set: ' + FB.CUES[top[0]].toLowerCase() : '';
}
function deltaText(cur, prev, lowerIsBetter, unit, dec) {
  if (!Number.isFinite(cur) || !Number.isFinite(prev)) return 'no earlier session to compare';
  const d = cur - prev;
  if (Math.abs(d) < Math.pow(10, -dec) / 2) return 'same as last session';
  const better = lowerIsBetter ? d < 0 : d > 0;
  return `<b>${d > 0 ? '▲' : '▼'} ${Math.abs(d).toFixed(dec)}${unit}</b> ${better ? 'better' : 'worse'} than last session`;
}

function renderSession() {
  const sel = $('selSession');
  const ss = sessions();
  sel.innerHTML = ss.slice().reverse().map((s, i) => {
    const label = s.id === state.session ? `This session (${s.n})`
      : `${new Date(s.first).toLocaleDateString()} (${s.n})`;
    return `<option value="${s.id}"${s.id === state.viewSession ? ' selected' : ''}>${label}</option>`;
  }).join('');
  const club = $('selClubS').value;
  const putt = club === 'putter';
  const view = sessionSwings(state.viewSession);
  const cs = view.filter((s) => s.club === club);
  const idx = ss.findIndex((s) => s.id === state.viewSession);
  let prevList = [];
  for (let i = idx - 1; i >= 0 && !prevList.length; i--) prevList = sessionSwings(ss[i].id).filter((s) => s.club === club);
  const a = stats(cs), b = stats(prevList);
  $('consTitle').textContent = `Session summary · ${CLUBS[club].label} · ${a.n} swing${a.n === 1 ? '' : 's'}`;
  let t = tile('In the zone', `${fmt(a.hitPct, 0)} %`, deltaText(a.hitPct, b.hitPct, false, ' pts', 0))
    + tile('Tempo', `${fmt(a.tMean, 2)} ± ${fmt(a.tSd, 2)}`, deltaText(a.tSd, b.tSd, true, ' spread', 2))
    + tile('Face at impact', `${fmt(a.fMean, 1)}° ± ${fmt(a.fSd, 1)}°`, deltaText(a.fSd, b.fSd, true, '° spread', 1));
  if (!putt) t += tile('Clubhead speed', `${fmt(a.vMean, 0)} ± ${fmt(a.vSd, 1)}`, deltaText(a.vMean, b.vMean, false, ' mph', 1));
  t += tile('Best streak', `${a.best}`, 'swings in a row in the zone');
  if (a.feelN) t += tile('Feel matched', `${fmt(a.feelPct, 0)} %`, `of ${a.feelN} self-checks`);
  $('tiles').innerHTML = t;

  const lastW = cs.length ? cs[cs.length - 1].v : null;
  const T = putt ? 2 : 3;
  const tw = lastW ? lastW.tw : FB.SPEC[putt ? 'putt' : 'full'].tempo[1];
  const pts = (fn, dec, unit) => cs.map((s, i) => ({
    n: i + 1, y: fn(s), hollow: !s.impact,
    tip: `Swing ${i + 1}${s.impact ? '' : ' (practice)'} · <b>${fn(s).toFixed(dec)}${unit}</b> · ${s.v.inZone ? 'in the zone' : 'outside'}`,
  }));
  const axis = `swing number (${CLUBS[club].label})`;
  $('tempoSub').textContent = `Shaded: current zone ${(T - tw).toFixed(2)}–${(T + tw).toFixed(2)} · hollow dot = practice swing`;
  lineChart($('chTempo'), pts((s) => s.tempo.ratio, 2, ' : 1'),
    { band: [T - tw, T + tw], target: T, dec: 2, axisTitle: axis, empty: 'No swings with this club in this session', aria: 'Tempo ratio per swing' });
  $('speedCard').hidden = putt;
  if (!putt) lineChart($('chSpeed'), pts((s) => s.speed.head_mph, 1, ' mph').filter((p, i) => cs[i].impact),
    { dec: 0, axisTitle: axis, empty: 'No ball-struck swings with this club', aria: 'Clubhead speed per swing' });
  lineChart($('chFace'), pts((s) => s.face.angle_deg, 1, '°'),
    { zero: true, dec: 1, axisTitle: axis, empty: 'No swings with this club in this session', aria: 'Face angle per swing' });

  $('tbl').querySelector('tbody').innerHTML = sessionAll(state.viewSession).slice().reverse().map((s, i) => {
    const [k, ct] = CONF[s.quality.conf] || CONF.medium;
    return `<tr class="${i === 0 ? 'latest' : ''}"><td>${s.id}</td><td>${timeText(s)}</td>` +
      `<td>${CLUBS[s.club] ? CLUBS[s.club].label : esc(s.club)}</td>` +
      `<td><span class="status">${s.v.partial ? ICON.neutral + 'partial' : s.v.inZone ? ICON.good + 'in' : ICON.warning + 'out'}</span></td>` +
      `<td>${s.tempo.ratio.toFixed(2)}</td><td>${s.tempo.back_s.toFixed(2)}</td><td>${s.tempo.down_s.toFixed(2)}</td>` +
      `<td>${s.club === 'putter' || !s.impact ? '–' : s.speed.head_mph.toFixed(1)}</td><td>${s.face.angle_deg.toFixed(1)}</td>` +
      `<td>${s.feel ? (s.feelMatch ? 'matched' : 'differed') : ''}</td><td><span class="status" title="${ct}">${ICON[k]}${s.quality.conf}</span></td></tr>`;
  }).join('') || '<tr><td colspan="11" style="text-align:left;color:var(--text-3)">No swings in this session yet.</td></tr>';
}

function renderProgress() {
  const club = $('selClubP').value;
  const putt = club === 'putter';
  const rows = sessions().map((s, i) => ({ i, s, list: sessionSwings(s.id).filter((x) => x.club === club) }))
    .filter((r) => r.list.length >= 3)
    .map((r, j) => ({ ...r, n: `S${j + 1}`, st: stats(r.list) }));
  const axis = `session (${CLUBS[club].label})`;
  const mk = (fn, dec, unit) => rows.map((r) => ({
    n: r.n, y: fn(r.st),
    tip: `${r.n} · ${new Date(r.s.first).toLocaleDateString()} · <b>${fn(r.st).toFixed(dec)}${unit}</b> · ${r.st.n} swings`,
  })).filter((p) => Number.isFinite(p.y));
  const empty = 'Needs at least one session with 3+ swings with this club';
  lineChart($('chpHit'), mk((s) => s.hitPct, 0, ' %'), { dec: 0, floor: 0, ceil: 100, axisTitle: axis, empty, aria: 'Swings in the zone per session' });
  lineChart($('chpTempo'), mk((s) => s.tSd, 2, ''), { dec: 2, floor: 0, axisTitle: axis, empty, aria: 'Tempo spread per session' });
  lineChart($('chpFace'), mk((s) => s.fSd, 1, '°'), { dec: 1, floor: 0, axisTitle: axis, empty, aria: 'Face spread per session' });
  $('progSpeedCard').hidden = putt;
  if (!putt) lineChart($('chpSpeed'), mk((s) => s.vMean, 1, ' mph'), { dec: 0, axisTitle: axis, empty, aria: 'Average speed per session' });

  if (!rows.length) {
    $('nextText').textContent = 'Practise a session with this club to get a suggestion.';
    $('bests').innerHTML = '';
    return;
  }
  const lastRow = rows[rows.length - 1];
  const t = lastRow.list, tIn = t.filter((s) => s.v.tempoIn).length / t.length;
  const fl = t.filter((s) => s.impact), fIn = fl.length ? fl.filter((s) => s.v.faceIn).length / fl.length : 1;
  const focus = tIn <= fIn ? 'tempo' : 'face';
  const pct = Math.round(100 * Math.min(tIn, fIn));
  $('nextText').innerHTML = focus === 'tempo'
    ? `<b>Tempo</b>: ${pct} % of swings were in the tempo zone last session. Practise in Learning mode and think "${FB.CUES[mostOut(t, ['tempo_low', 'tempo_high'])].toLowerCase()}".`
    : `<b>Face at impact</b>: ${pct} % of ball-struck swings were in the face zone last session. Think "${FB.CUES[mostOut(t, ['face_open', 'face_closed'])].toLowerCase()}".`;
  const valid = rows.filter((r) => r.st.n >= 10);
  const bestHit = valid.reduce((m, r) => (r.st.hitPct > (m ? m.st.hitPct : -1) ? r : m), null);
  const bestTempo = valid.filter((r) => Number.isFinite(r.st.tSd)).reduce((m, r) => (!m || r.st.tSd < m.st.tSd ? r : m), null);
  const bestStreak = rows.reduce((m, r) => (r.st.best > (m ? m.st.best : -1) ? r : m), null);
  $('bests').innerHTML =
    tile('Most in the zone', bestHit ? `${bestHit.st.hitPct.toFixed(0)} %` : '–', bestHit ? `${bestHit.n} · sessions of 10+ swings` : 'needs 10+ swings')
    + tile('Most repeatable tempo', bestTempo ? `± ${bestTempo.st.tSd.toFixed(2)}` : '–', bestTempo ? bestTempo.n : '')
    + tile('Longest streak', bestStreak ? `${bestStreak.st.best}` : '–', bestStreak ? `${bestStreak.n} · swings in a row` : '');
}
function mostOut(list, cues) {
  const c = Object.fromEntries(cues.map((k) => [k, 0]));
  list.forEach((s) => { if (s.v.cue in c) c[s.v.cue]++; });
  return Object.entries(c).sort((a, b) => b[1] - a[1])[0][0];
}

function renderSetup() {
  $('selFbMode').value = state.fbMode;
  $('selZoneMode').value = state.zoneMode;
  const parts = Object.entries(state.zones).map(([club, z]) =>
    `${CLUBS[club] ? CLUBS[club].label : club}: tempo ±${z.tempoW.toFixed(2)}, face ±${z.faceW.toFixed(1)}°`);
  $('zoneInfo').textContent = parts.length ? 'Current zones: ' + parts.join(' · ') : 'Zones start wide and adapt after every 5 swings.';
  renderSpeedCal();
}

// speed calibration (FR-11): lever = v_launch_monitor / omega - hands_to_head
let fittedLever = null;
function renderSpeedCal() {
  const club = state.club;
  $('speedCalCard').hidden = club === 'putter';
  if (club === 'putter') return;
  const view = sessionSwings(state.session).filter((s) => s.club === club && s.impact).slice(-5);
  const grid = $('calibGrid');
  const prev = {};
  grid.querySelectorAll('input').forEach((inp) => { prev[inp.dataset.key] = inp.value; });
  grid.innerHTML = view.length ? view.map((s) =>
    `<span>Swing ${s.id}</span><span>${s.speed.head_mph.toFixed(1)} mph sensor</span>` +
    `<input type="number" inputmode="decimal" step="0.1" min="20" max="160" placeholder="launch mph" data-key="${s.key}" ` +
    `value="${prev[s.key] ?? (state.demo && s.demo_true_mph ? s.demo_true_mph : '')}" aria-label="Launch monitor speed for swing ${s.id}">`).join('')
    : '<span class="notice">Hit a few balls with this club first.</span>';
  grid.querySelectorAll('input').forEach((inp) => inp.addEventListener('input', computeLever));
  computeLever();
}
function computeLever() {
  const club = CLUBS[state.club];
  const lam = [];
  $('calibGrid').querySelectorAll('input').forEach((inp) => {
    const v = parseFloat(inp.value);
    const s = state.byKey.get(inp.dataset.key);
    if (s && v > 20 && s.speed.club_impact_dps > 100) lam.push((v * MPH) / (s.speed.club_impact_dps * Math.PI / 180) - club.hth);
  });
  const cur = state.status && state.status.club === state.club && state.status.lever ? state.status.lever : club.lever;
  if (lam.length < 3) {
    fittedLever = null;
    $('calibResult').textContent = `Current speed lever ${cur.toFixed(3)} m. Enter at least 3 launch-monitor speeds.`;
  } else {
    fittedLever = mean(lam);
    const change = ((club.hth + fittedLever) / (club.hth + cur) - 1) * 100;
    $('calibResult').textContent = `Fitted lever ${fittedLever.toFixed(3)} m (now ${cur.toFixed(3)} m, spread ± ${fmt(sd(lam), 3)} m): ` +
      `speeds will read ${change >= 0 ? '+' : ''}${change.toFixed(1)} %.`;
  }
  $('btnLeverApply').disabled = !(fittedLever !== null && state.connected);
  $('btnLeverReset').disabled = !state.connected;
}

function exportCsv(list, name) {
  const head = 'id,session,time,club,mode,in_zone,cue,tempo_zone,face_zone,tempo_ratio,backswing_s,downswing_s,backswing_deg,head_mph,face_deg,closure_dps,impact,confidence,feel,class,follow_s,total_s';
  const mv = (s, k) => (s.m && s.m[k] && s.m[k].v !== null && s.m[k].v !== undefined ? s.m[k].v : '');  // schema 2
  const lines = list.map((s) => [s.id, s.session, new Date(tOf(s)).toISOString(), s.club, s.mode, s.v.inZone, s.v.cue || '',
    s.v.tw.toFixed(3), s.v.fw.toFixed(2), s.tempo.ratio, s.tempo.back_s, s.tempo.down_s, s.backswing_deg, s.speed.head_mph,
    s.face.angle_deg, s.face.closure_dps, s.impact, s.quality.conf, s.feel || '', s.cls || '', mv(s, 'follow_s'),
    mv(s, 'total_s')].join(','));
  download(name, [head, ...lines].join('\n'));
}

// ------------------------------------------------------------------ wiring
async function init() {
  if (!navigator.bluetooth) $('btNotice').hidden = false;
  state.fbMode = lsGet('gs.fbmode', 'every');
  state.zoneMode = lsGet('gs.zonemode', 'auto');
  await dbOpen();
  for (const s of await dbAll()) { state.all.push(s); state.byKey.set(s.key, s); }
  recomputeZones();
  state.session = TEST ? null : lsGet('gs.session', null);
  if (!state.session) newSession();
  state.viewSession = state.session;
  const prev = sessionSwings(state.session);
  if (prev.length) setClub(prev[prev.length - 1].club, false);

  $('btnConnect').addEventListener('click', () => {
    if (state.connected && state.device) state.device.gatt.disconnect();
    else connect();
  });
  $('btnDemo').addEventListener('click', startDemo);
  for (const t of ['now', 'session', 'progress', 'setup']) $('t-' + t).addEventListener('click', () => showTab(t));
  $('selClub').addEventListener('change', (e) => setClub(e.target.value, true));
  $('selClubS').addEventListener('change', () => renderSession());
  $('selClubP').addEventListener('change', () => renderProgress());
  document.querySelectorAll('.seg button').forEach((b) => b.addEventListener('click', () => setMode(b.dataset.mode, true)));
  $('selSession').addEventListener('change', (e) => { state.viewSession = e.target.value; renderSession(); });
  $('btnNewSession').addEventListener('click', () => { newSession(); render(); });
  $('btnCsv').addEventListener('click', () => exportCsv(sessionAll(state.viewSession), `golfsense_${state.viewSession}.csv`));
  $('btnCsvAll').addEventListener('click', () => exportCsv(state.all.slice().sort(chrono), 'golfsense_all.csv'));
  $('btnClear').addEventListener('click', () => {
    if (!confirm('Delete every swing stored on this phone? This cannot be undone.')) return;
    dbDelete(state.all.map((s) => s.key));
    state.all = [];
    state.byKey = new Map();
    state.zones = {};
    newSession();
    render();
  });
  $('btnFeelGood').addEventListener('click', () => answerFeel('good'));
  $('btnFeelOff').addEventListener('click', () => answerFeel('off'));
  $('btnDetails').addEventListener('click', () => { state.detailsShown = true; renderNow(); });
  $('selFbMode').addEventListener('change', (e) => {
    state.fbMode = e.target.value;
    lsSet('gs.fbmode', state.fbMode);
    state.setCount = 0;
    state.pending = null;
    sendModes();
    render();
  });
  $('selZoneMode').addEventListener('change', (e) => {
    state.zoneMode = e.target.value;
    lsSet('gs.zonemode', state.zoneMode);
    sendModes();
    recomputeZones();
    render();
  });
  $('btnSync').addEventListener('click', syncFromDevice);
  $('btnRaw').addEventListener('click', () => {
    const mine = state.all.filter((s) => s.source === state.source);
    if (mine.length) send({ c: 'raw', id: mine[mine.length - 1].id });
  });
  $('btnRawLast').addEventListener('click', () => send({ c: 'raw', last: true }));
  $('btnRec').addEventListener('click', () => startRecording(5));
  $('btnCal1').addEventListener('click', () => { send({ c: 'cal', step: 1 }); $('calState').textContent = 'Step 1: hold the club vertical, grip up…'; });
  $('btnCal2').addEventListener('click', () => { send({ c: 'cal', step: 2 }); $('calState').textContent = 'Step 2: club flat, face up…'; });
  $('btnLeverApply').addEventListener('click', () => {
    if (fittedLever !== null) { send({ c: 'lever', value: Number(fittedLever.toFixed(4)) }); log(`speed lever ${fittedLever.toFixed(3)} m sent`); }
  });
  $('btnLeverReset').addEventListener('click', () => send({ c: 'lever', value: 0 }));
  let rt;
  window.addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(render, 150); });
  if (!TEST && 'serviceWorker' in navigator &&
      (location.protocol === 'https:' || ['localhost', '127.0.0.1'].includes(location.hostname)))
    navigator.serviceWorker.register('sw.js').catch(() => {});
  updateButtons();
  render();
}

// hooks for web/dev/tests.html (UX-1, UX-10)
window.GS_TEST = {
  state, loadHistory, ingest, render, showTab, recomputeZones, handleMessage, view3d: () => view3d,
  newSession, setFbMode: (m) => { state.fbMode = m; state.setCount = 0; state.pending = null; },
};
init();
