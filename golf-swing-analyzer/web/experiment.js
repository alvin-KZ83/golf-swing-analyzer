'use strict';
// Experiment step 1 download page (experiment.html, docs/10_experiment.md).
// Talks to the StickS3 firmware in Experiment mode (env sticks3; a double press of the side key
// switches between Swing and Experiment mode, docs/03 §6.1) over USB with Web Serial
// (desktop Chrome or Edge): sets the stick's clock, lists the recordings, downloads them with
// "exp get <id>" (base64 lines + CRC-32) and saves one ZIP with, per recording:
//   rNNNN.gsx         everything the stick recorded (read by sim/exp_report.py)
//   rNNNN_imu.csv     accelerometer (g) and gyro (deg/s), seconds from the button press
//   rNNNN_raw.csv     the brief's raw CSV (raw counts) + rNNNN_raw.json: sim/raw_report.py swing
//   rNNNN_mic.wav     the microphone, 16-bit mono
//   rNNNN_events.csv  buttons, countdown lights, start and stop
//   rNNNN_slow.csv    temperatures, battery, USB voltage, charging
//   rNNNN_meta.json   the recording's settings + clock fits
// The .gsx format: firmware/src/exp/exp_format.h (the Python twin is sim/swingsim/gsx.py).
// Exposed as window.GSExperiment; the pure functions also load in Node (tests).
(function (root) {
  // ------------------------------------------------------------ CRC-32 (zlib)
  const CRC_TABLE = (() => {
    const t = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1;
      t[n] = c >>> 0;
    }
    return t;
  })();
  function crc32(bytes, crc) {
    let c = (crc === undefined ? 0 : crc) ^ 0xFFFFFFFF;
    for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xFF] ^ (c >>> 8);
    return (c ^ 0xFFFFFFFF) >>> 0;
  }
  const hex8 = (v) => (v >>> 0).toString(16).padStart(8, '0');

  // ------------------------------------------------------------ .gsx reader
  const SLOW_NAMES = { 1: 'imu_temp_c', 2: 'chip_temp_c', 3: 'battery_mv', 4: 'vbus_mv', 5: 'charging', 6: 'battery_pct' };
  const EVENT_NAMES = {
    1: 'start', 2: 'red_on', 3: 'light_off', 4: 'green_on', 5: 'stop', 6: 'timeout', 10: 'btn_a_down', 11: 'btn_a_up',
    12: 'btn_b_down', 13: 'btn_b_up', 20: 'mic_lost', 21: 'imu_gap',
  };
  const ascii = (u8) => String.fromCharCode.apply(null, Array.from(u8));

  function parseGsx(u8) {
    const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
    if (u8.length < 4 || ascii(u8.subarray(0, 4)) !== 'GSX1') throw new Error('not a .gsx file (magic)');
    const rec = {
      meta: {}, imu: new Int16Array(0), gaps: [], polls: [], mic: new Int16Array(0), micBlocks: [], slow: [],
      events: [], extra: {},
    };
    const t64 = (o) => Number(dv.getBigInt64(o, true));
    const records = (p, n, tag, f) => {
      if (n % 16) throw new Error(`${tag}: ${n} bytes is not a whole number of records`);
      const out = [];
      for (let o = p; o < p + n; o += 16) out.push(f(o));
      return out;
    };
    const int16s = (p, n, tag) => {
      if (n % 2) throw new Error(`${tag}: odd length ${n}`);
      const a = new Int16Array(n / 2);
      for (let i = 0; i < a.length; i++) a[i] = dv.getInt16(p + 2 * i, true);
      return a;
    };
    let pos = 4;
    while (pos < u8.length) {
      if (pos + 8 > u8.length) throw new Error(`truncated section header at byte ${pos}`);
      const tag = ascii(u8.subarray(pos, pos + 4));
      const n = dv.getUint32(pos + 4, true);
      pos += 8;
      if (pos + n > u8.length) throw new Error(`section ${tag} truncated: ${n} bytes declared, ${u8.length - pos} left`);
      const p = pos;
      pos += n;
      switch (tag) {
        case 'META': rec.meta = JSON.parse(new TextDecoder().decode(u8.subarray(p, p + n))); break;
        case 'IMUS': rec.imu = int16s(p, n, tag); break;
        case 'MICS': rec.mic = int16s(p, n, tag); break;
        case 'IMUK': rec.gaps = records(p, n, tag, (o) => ({ index: dv.getInt32(o, true), k: dv.getInt32(o + 4, true), lost: dv.getInt32(o + 8, true) })); break;
        case 'POLL': rec.polls = records(p, n, tag, (o) => ({ t_us: t64(o), k_end: dv.getInt32(o + 8, true), fifo_bytes: dv.getUint16(o + 12, true), frames: dv.getUint16(o + 14, true) })); break;
        case 'MICT': rec.micBlocks = records(p, n, tag, (o) => ({ t_us: t64(o), n_end: dv.getUint32(o + 8, true), flags: dv.getUint32(o + 12, true) })); break;
        case 'SLOW': rec.slow = records(p, n, tag, (o) => ({ t_us: t64(o), kind: dv.getUint32(o + 8, true), value: dv.getFloat32(o + 12, true) })); break;
        case 'EVNT': rec.events = records(p, n, tag, (o) => ({ t_us: t64(o), code: dv.getUint32(o + 8, true), arg: dv.getInt32(o + 12, true) })); break;
        default: rec.extra[tag] = u8.slice(p, p + n);
      }
    }
    if (rec.imu.length % 6) throw new Error(`IMUS: ${rec.imu.length} values is not a whole number of frames`);
    rec.nFrames = rec.imu.length / 6;
    return rec;
  }

  // t(i) ~= t0 + period * i, fitted to the lower edge of the stamps (a stamp is taken after its
  // sample, never before). Same as gsx.fit_clock in Python.
  function fitClock(idx, t, q) {
    q = q === undefined ? 0.02 : q;
    const n = idx.length;
    if (n < 2) return null;
    let mi = 0, mt = 0;
    for (let j = 0; j < n; j++) { mi += idx[j]; mt += t[j]; }
    mi /= n; mt /= n;
    let sxy = 0, sxx = 0;
    for (let j = 0; j < n; j++) { const di = idx[j] - mi; sxy += di * (t[j] - mt); sxx += di * di; }
    if (sxx === 0) return null;
    const b = sxy / sxx;
    const a = mt - b * mi;
    const r = new Float64Array(n);
    for (let j = 0; j < n; j++) r[j] = t[j] - (a + b * idx[j]);
    const s = Float64Array.from(r).sort();
    const quant = (qq) => { const x = qq * (n - 1); const lo = Math.floor(x); const hi = Math.min(lo + 1, n - 1); return s[lo] + (s[hi] - s[lo]) * (x - lo); };
    const edge = quant(q);
    const late = Array.from(r, (v) => v - edge).sort((x, y) => x - y);
    const med = n % 2 ? late[(n - 1) / 2] : (late[n / 2 - 1] + late[n / 2]) / 2;
    return { t_us0: a + edge, period_us: b, rate_hz: 1e6 / b, n, late_us_median: med, late_us_max: late[n - 1] };
  }

  function names(meta, section, key, fallback) {
    const m = meta && meta[section] && meta[section][key];
    return m && typeof m === 'object' ? m : fallback;
  }

  // Times and scales derived from a parsed recording.
  function derive(rec) {
    const m = rec.meta || {};
    const im = m.imu || {};
    let t0 = Number.isFinite(m.t0_us) ? m.t0_us : null;
    if (t0 === null) { const s = rec.events.find((e) => e.code === 1); t0 = s ? s.t_us : rec.polls.length ? rec.polls[0].t_us : 0; }
    // the sample index of every frame (frames lost in a FIFO gap are counted)
    const n = rec.nFrames;
    const k = new Float64Array(n);
    let gi = 0, off = 0;
    for (let i = 0; i < n; i++) {
      while (gi < rec.gaps.length && rec.gaps[gi].index <= i) { off = rec.gaps[gi].k - rec.gaps[gi].index; gi++; }
      k[i] = i + off;
    }
    const pol = rec.polls.filter((p) => p.frames > 0);
    const imuClock = pol.length >= 2 ? fitClock(pol.map((p) => p.k_end), pol.map((p) => p.t_us)) : null;
    const odr = Number(im.odr_hz) || 1600;
    const tImu = new Float64Array(n);
    for (let i = 0; i < n; i++) tImu[i] = imuClock ? (imuClock.t_us0 + imuClock.period_us * k[i] - t0) / 1e6 : (k[i] - k[0]) / odr;
    const micRate = Number(m.mic && m.mic.rate_hz) || 16000;
    const micClock = rec.micBlocks.length >= 2 ? fitClock(rec.micBlocks.map((b) => b.n_end - 1), rec.micBlocks.map((b) => b.t_us)) : null;
    const micT0 = micClock ? (micClock.t_us0 - t0) / 1e6 : 0;
    return {
      t0_us: t0, k, tImu, imuClock, micClock, micRate, micT0,
      lsbDps: Number(im.lsb_per_dps) || 16.384, lsbG: Number(im.lsb_per_g) || 2048,
      slowNames: names(m, 'slow', 'kinds', SLOW_NAMES), eventNames: names(m, 'events', 'codes', EVENT_NAMES),
      lost: rec.gaps.reduce((s, g) => s + g.lost, 0),
    };
  }

  // ------------------------------------------------------------ files for one recording
  function wav(pcm, rate) {
    const n = pcm.length;
    const b = new Uint8Array(44 + 2 * n);
    const dv = new DataView(b.buffer);
    const str = (o, s) => { for (let i = 0; i < s.length; i++) b[o + i] = s.charCodeAt(i); };
    str(0, 'RIFF'); dv.setUint32(4, 36 + 2 * n, true); str(8, 'WAVE');
    str(12, 'fmt '); dv.setUint32(16, 16, true); dv.setUint16(20, 1, true); dv.setUint16(22, 1, true);
    dv.setUint32(24, rate, true); dv.setUint32(28, rate * 2, true); dv.setUint16(32, 2, true); dv.setUint16(34, 16, true);
    str(36, 'data'); dv.setUint32(40, 2 * n, true);
    for (let i = 0; i < n; i++) dv.setInt16(44 + 2 * i, pcm[i], true);
    return b;
  }

  const fx = (v, d) => (Number.isFinite(v) ? v.toFixed(d) : '');

  function imuCsv(rec, d) {
    const rows = ['t_s,seq,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps,gap'];
    const a = rec.imu;
    let gi = 0;
    for (let i = 0; i < rec.nFrames; i++) {
      let gap = 0;
      while (gi < rec.gaps.length && rec.gaps[gi].index <= i) { if (rec.gaps[gi].index === i) gap = rec.gaps[gi].lost; gi++; }
      const o = 6 * i;
      rows.push([fx(d.tImu[i], 6), d.k[i], fx(a[o + 3] / d.lsbG, 5), fx(a[o + 4] / d.lsbG, 5), fx(a[o + 5] / d.lsbG, 5),
        fx(a[o] / d.lsbDps, 3), fx(a[o + 1] / d.lsbDps, 3), fx(a[o + 2] / d.lsbDps, 3), gap].join(','));
    }
    return rows.join('\n') + '\n';
  }

  function eventsCsv(rec, d) {
    const rows = ['t_s,event,arg'];
    for (const e of rec.events) rows.push([fx((e.t_us - d.t0_us) / 1e6, 6), d.eventNames[e.code] || 'code' + e.code, e.arg].join(','));
    return rows.join('\n') + '\n';
  }

  function slowCsv(rec, d) {
    const rows = ['t_s,sensor,value'];
    for (const s of rec.slow) rows.push([fx((s.t_us - d.t0_us) / 1e6, 6), d.slowNames[s.kind] || 'kind' + s.kind, +s.value.toFixed(3)].join(','));
    return rows.join('\n') + '\n';
  }

  function clockJson(c) {
    return c && { rate_hz: +c.rate_hz.toFixed(3), period_us: +c.period_us.toFixed(4), stamps: c.n,
      late_us_median: Math.round(c.late_us_median), late_us_max: Math.round(c.late_us_max) };
  }

  // name: "r0007.gsx". Returns { files: [{ name, data }], summary }.
  function buildFiles(name, bytes, ctx) {
    ctx = ctx || {};
    const base = name.replace(/\.gsx$/i, '');
    const rec = parseGsx(bytes);
    const d = derive(rec);
    const m = rec.meta;
    const im = m.imu || {};
    const dir = ctx.flat ? '' : base + '/';
    const files = [{ name: `${dir}${base}.gsx`, data: bytes }];
    files.push({ name: `${dir}${base}_imu.csv`, data: imuCsv(rec, d) });
    const RX = root.GSRawExport;
    if (RX && rec.nFrames) {
      // the brief's raw CSV + metadata (sim/raw_report.py swing): payload = IMUS as is
      const payload = new Uint8Array(rec.imu.buffer.slice(0));
      const gaps = rec.gaps.filter((g, j) => j > 0 || g.lost > 0).map((g) => [g.index, g.lost]);
      const rm = {
        t: 'raw_begin', kind: 'experiment', id: m.rec !== undefined ? m.rec : base, n: rec.nFrames,
        fs: d.imuClock ? d.imuClock.rate_hz : Number(im.odr_hz) || null, lsb_g: d.lsbDps, lsb_a: d.lsbG,
        k0: rec.gaps.length ? rec.gaps[0].k : null, gaps, gaps_more: 0, rng_g: im.range_dps, rng_a: im.range_g,
        odr_req: im.odr_hz, regs: im.regs || null, fw: m.fw || null,
      };
      if (payload.length) {
        // GSRawExport reads little-endian int16 from the bytes: IMUS is little-endian already on
        // every browser platform; rebuild it explicitly to be safe
        const dv = new DataView(payload.buffer);
        for (let i = 0; i < rec.imu.length; i++) dv.setInt16(2 * i, rec.imu[i], true);
      }
      const r = RX.build(rm, payload, { session: ctx.session || 'experiment', received: ctx.received || null });
      files.push({ name: `${dir}${base}_raw.csv`, data: r.csv }, { name: `${dir}${base}_raw.json`, data: r.json });
    }
    files.push({ name: `${dir}${base}_mic.wav`, data: wav(rec.mic, d.micRate) });
    files.push({ name: `${dir}${base}_events.csv`, data: eventsCsv(rec, d) });
    files.push({ name: `${dir}${base}_slow.csv`, data: slowCsv(rec, d) });
    const derived = {
      note: 'computed by the download page (web/experiment.js) from the recording; t_s = seconds from the button press',
      imu: {
        frames: rec.nFrames, first_k: rec.nFrames ? d.k[0] : null, lost: d.lost, clock: clockJson(d.imuClock),
        t_first_s: rec.nFrames ? +d.tImu[0].toFixed(6) : null, t_last_s: rec.nFrames ? +d.tImu[rec.nFrames - 1].toFixed(6) : null,
      },
      mic: {
        samples: rec.mic.length, wav_rate_hz: d.micRate, clock: clockJson(d.micClock), t_first_s: +d.micT0.toFixed(6),
        wav_note: 'the WAV is written at the nominal rate; its first sample is at t_first_s',
      },
      unknown_sections: Object.keys(rec.extra),
    };
    files.push({ name: `${dir}${base}_meta.json`, data: JSON.stringify(Object.assign({}, m, { derived }), null, 2) + '\n' });
    const summary = {
      name, frames: rec.nFrames, lost: d.lost, mic: rec.mic.length, dur_s: m.dur_s,
      imu_hz: d.imuClock ? d.imuClock.rate_hz : null, mic_hz: d.micClock ? d.micClock.rate_hz : null,
    };
    return { files, summary };
  }

  const README = [
    'GolfSense Experiment step 1 recordings (StickS3, all sensors, no processing on the stick).',
    'One folder per recording (rNNNN = the stick\'s recording number). Times t_s are seconds from',
    'the button press that started the recording; the countdown (red, red, green) is included, so',
    'the first seconds are the club held still at address.',
    '',
    '  rNNNN.gsx         everything, as recorded: for sim/exp_report.py (docs/10_experiment.md)',
    '  rNNNN_imu.csv     BMI270 at 1600 Hz: accelerometer in g, gyro in deg/s, sensor axes;',
    '                    seq = the sensor\'s sample number, gap = samples lost just before this row',
    '  rNNNN_raw.csv     the same samples as raw counts in the brief\'s CSV format, with',
    '  rNNNN_raw.json    its metadata: python sim/raw_report.py swing rNNNN_raw.csv',
    '  rNNNN_mic.wav     the microphone, 16-bit mono, unity gain (opens in Audacity etc.);',
    '                    its first sample is at mic.t_first_s in rNNNN_meta.json',
    '  rNNNN_events.csv  button presses and releases, countdown lights, start, stop',
    '  rNNNN_slow.csv    IMU and chip temperature, battery and USB voltage, charging',
    '  rNNNN_meta.json   sensor settings, scale factors and the measured sample rates',
    '',
  ].join('\n');

  // ------------------------------------------------------------ ZIP (stored, no compression)
  function dosTime(date) {
    const d = date || new Date();
    const time = (d.getHours() << 11) | (d.getMinutes() << 5) | (d.getSeconds() >> 1);
    const day = ((Math.max(1980, d.getFullYear()) - 1980) << 9) | ((d.getMonth() + 1) << 5) | d.getDate();
    return [time, day];
  }

  function zip(files, date) {
    const enc = new TextEncoder();
    const [tm, dt] = dosTime(date);
    const parts = [];
    const central = [];
    let off = 0;
    for (const f of files) {
      const name = enc.encode(f.name);
      const data = typeof f.data === 'string' ? enc.encode(f.data) : f.data;
      const crc = crc32(data);
      const h = new Uint8Array(30 + name.length);
      const v = new DataView(h.buffer);
      v.setUint32(0, 0x04034b50, true); v.setUint16(4, 20, true); v.setUint16(6, 0x0800, true); v.setUint16(8, 0, true);
      v.setUint16(10, tm, true); v.setUint16(12, dt, true); v.setUint32(14, crc, true);
      v.setUint32(18, data.length, true); v.setUint32(22, data.length, true); v.setUint16(26, name.length, true);
      h.set(name, 30);
      const c = new Uint8Array(46 + name.length);
      const w = new DataView(c.buffer);
      w.setUint32(0, 0x02014b50, true); w.setUint16(4, 20, true); w.setUint16(6, 20, true); w.setUint16(8, 0x0800, true);
      w.setUint16(12, tm, true); w.setUint16(14, dt, true); w.setUint32(16, crc, true);
      w.setUint32(20, data.length, true); w.setUint32(24, data.length, true); w.setUint16(28, name.length, true);
      w.setUint32(42, off, true);
      c.set(name, 46);
      parts.push(h, data);
      central.push(c);
      off += h.length + data.length;
    }
    const cdSize = central.reduce((s, c) => s + c.length, 0);
    const end = new Uint8Array(22);
    const e = new DataView(end.buffer);
    e.setUint32(0, 0x06054b50, true); e.setUint16(8, files.length, true); e.setUint16(10, files.length, true);
    e.setUint32(12, cdSize, true); e.setUint32(16, off, true);
    const all = parts.concat(central, [end]);
    const out = new Uint8Array(all.reduce((s, p) => s + p.length, 0));
    let p = 0;
    for (const a of all) { out.set(a, p); p += a.length; }
    return out;
  }

  // ------------------------------------------------------------ USB transfer ("exp get <id>")
  function b64bytes(s) {
    const bin = atob(s);
    const u = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
    return u;
  }

  // Feed it serial lines; it returns { type: 'begin' | 'data' | 'done', ... } for transfer lines
  // and null for anything else. Throws if a file arrives damaged (length, lines or CRC).
  function TransferCollector() {
    let cur = null;
    this.active = () => cur !== null;
    this.line = (line) => {
      line = line.replace(/\r$/, '');
      if (line.startsWith('exp_begin ')) {
        if (cur) throw new Error(`file ${cur.name}: no exp_end before the next exp_begin`);
        const h = JSON.parse(line.slice(10));
        cur = { id: h.id, name: h.name, bytes: h.bytes, parts: [], got: 0, lines: 0, crc: 0 };
        return { type: 'begin', id: h.id, name: h.name, bytes: h.bytes };
      }
      if (!cur) return null;
      if (line.startsWith('d ')) {
        const u = b64bytes(line.slice(2).trim());
        cur.parts.push(u);
        cur.got += u.length;
        cur.lines++;
        cur.crc = crc32(u, cur.crc);
        return { type: 'data', id: cur.id, got: cur.got, bytes: cur.bytes };
      }
      if (line.startsWith('exp_end ')) {
        const e = JSON.parse(line.slice(8));
        const c = cur;
        cur = null;
        if (e.id !== c.id) throw new Error(`file ${c.name}: exp_end for id ${e.id}`);
        if (c.got !== c.bytes || e.bytes !== c.bytes) throw new Error(`file ${c.name}: ${c.got} bytes received, ${c.bytes} sent`);
        if (e.lines !== c.lines) throw new Error(`file ${c.name}: ${c.lines} lines received, ${e.lines} sent`);
        if (hex8(c.crc) !== String(e.crc32).toLowerCase()) throw new Error(`file ${c.name}: CRC ${hex8(c.crc)}, expected ${e.crc32}`);
        const data = new Uint8Array(c.got);
        let p = 0;
        for (const u of c.parts) { data.set(u, p); p += u.length; }
        return { type: 'done', file: { id: c.id, name: c.name, data, crc32: c.crc } };
      }
      return null;
    };
  }

  // "exp time" takes the computer's local time
  function localTime(d) {
    const p = (v) => String(v).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
  }

  root.GSExperiment = { crc32, parseGsx, fitClock, derive, buildFiles, wav, zip, README, TransferCollector, localTime, b64bytes };

  // ============================================================ the page (browser only)
  if (typeof document === 'undefined' || !document.getElementById('expApp')) return;
  const $ = (id) => document.getElementById(id);
  const logEl = $('log');
  function log(s) {
    logEl.textContent += s + '\n';
    if (logEl.textContent.length > 60000) logEl.textContent = logEl.textContent.slice(-40000);
    logEl.scrollTop = logEl.scrollHeight;
  }
  function say(s, cls) { const n = $('state'); n.textContent = s; n.className = 'notice' + (cls ? ' ' + cls : ''); }
  const mb = (b) => (b / 1048576).toFixed(1) + ' MB';

  // ---- serial link: lines in, commands out
  let port = null, reader = null, writer = null;
  const listeners = new Set();
  let collector = null;  // the transfer in progress gets every line

  function onLine(line) {
    if (collector) { collector(line); return; }
    if (line.startsWith('d ')) return;
    if (line.length) log('< ' + line);
    for (const f of Array.from(listeners)) f(line);
    if (/^exp: saved #/.test(line)) refresh().catch(() => {});
    if (/^exp: GolfSense experiment recorder/.test(line)) log('(the stick restarted)');
  }

  async function readLoop() {
    const dec = new TextDecoder();
    let buf = '';
    for (;;) {
      let r;
      try { r = await reader.read(); } catch (e) { log('read error: ' + e.message); break; }
      if (r.done) break;
      buf += dec.decode(r.value, { stream: true });
      let i;
      while ((i = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, i).replace(/\r$/, '');
        buf = buf.slice(i + 1);
        try { onLine(line); } catch (e) { log('error: ' + e.message); }
      }
    }
    disconnected();
  }

  async function send(cmd) {
    log('> ' + cmd);
    await writer.write(new TextEncoder().encode(cmd + '\n'));
  }

  // send cmd and wait for the JSON reply {"t": want} (or exp_busy / exp_err / exp_mode: the stick is
  // in Swing mode)
  function ask(cmd, want, ms) {
    return new Promise((resolve, reject) => {
      const done = (fn, v) => { clearTimeout(timer); listeners.delete(f); fn(v); };
      const f = (line) => {
        if (line[0] !== '{') return;
        let j;
        try { j = JSON.parse(line); } catch (e) { return; }
        if (j.t === want) done(resolve, j);
        else if (j.t === 'exp_busy') done(reject, new Error('busy'));
        else if (j.t === 'exp_err') done(reject, new Error(j.msg || 'error'));
        else if (j.t === 'exp_mode') done(reject, Object.assign(new Error('swing mode'), { swingMode: true }));
      };
      const timer = setTimeout(() => done(reject, new Error(`no answer to "${cmd}"`)), ms || 4000);
      listeners.add(f);
      send(cmd).catch((e) => done(reject, e));
    });
  }

  let queue = Promise.resolve();
  function serial(fn) {  // one command at a time
    const p = queue.then(fn, fn);
    queue = p.catch(() => {});
    return p;
  }

  function getFile(id, onProgress) {
    return serial(() => new Promise((resolve, reject) => {
      const tc = new TransferCollector();
      let timer = null;
      const finish = (fn, v) => { clearTimeout(timer); collector = null; listeners.delete(f); fn(v); };
      const arm = () => { clearTimeout(timer); timer = setTimeout(() => finish(reject, new Error('the transfer stopped')), 8000); };
      const f = () => {};
      collector = (line) => {
        arm();
        if (!tc.active() && line[0] === '{') {
          try {
            const j = JSON.parse(line);
            if (j.t === 'exp_busy') return finish(reject, new Error('busy'));
            if (j.t === 'exp_err') return finish(reject, new Error(j.msg || 'error'));
          } catch (e) { /* not JSON */ }
        }
        let r;
        try { r = tc.line(line); } catch (e) { return finish(reject, e); }
        if (!r) { if (!tc.active() && line.length && !line.startsWith('d ')) log('< ' + line); return; }
        if (r.type === 'begin') log(`< receiving ${r.name}, ${r.bytes} bytes`);
        if (r.type === 'data' && onProgress) onProgress(r.got, r.bytes);
        if (r.type === 'done') { log(`< ${r.file.name}: ${r.file.data.length} bytes, CRC ok`); finish(resolve, r.file); }
      };
      arm();
      send('exp get ' + id).catch((e) => finish(reject, e));
    }));
  }

  // ---- state and table
  let files = [];        // from exp ls
  const got = new Map(); // id -> { name, data } downloaded this session

  function renderList() {
    const tb = $('recBody');
    tb.textContent = '';
    for (const f of files) {
      const tr = document.createElement('tr');
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.dataset.id = f.id;
      cb.checked = true;
      cb.setAttribute('aria-label', 'Select recording ' + f.id);
      const cells = [cb, '#' + f.id, f.rtc_start ? f.rtc_start.replace('T', ' ') : '(clock not set)', f.dur_s >= 0 ? f.dur_s.toFixed(1) + ' s' : '?',
        f.end || '?', mb(f.bytes), got.has(f.id) ? 'downloaded' : ''];
      for (const c of cells) {
        const td = document.createElement('td');
        if (typeof c === 'string') td.textContent = c; else td.appendChild(c);
        tr.appendChild(td);
      }
      tb.appendChild(tr);
    }
    $('recEmpty').hidden = files.length > 0;
    const on = !!port;
    for (const b of ['btnAll', 'btnSel', 'btnDel']) $(b).disabled = !on || files.length === 0;
    $('btnRefresh').disabled = !on;
  }

  function selected() {
    return Array.from(document.querySelectorAll('#recBody input[type=checkbox]:checked')).map((c) => Number(c.dataset.id));
  }

  function showInfo(j) {
    const parts = [`firmware ${j.fw}`, `${j.recs} recording${j.recs === 1 ? '' : 's'}`, `${mb(j.free)} free of ${mb(j.total)}`,
      `battery ${j.batt_pct}% (${(j.batt_mv / 1000).toFixed(2)} V)`, `stick clock ${j.rtc ? j.rtc.replace('T', ' ') : 'not set'}`];
    if (!j.imu_ok) parts.push('IMU FAILED');
    if (!j.mic_ok) parts.push('microphone FAILED');
    if (!j.fs_ok) parts.push('storage FAILED');
    if (j.err) parts.push(j.err);
    $('info').textContent = parts.join(' · ');
  }

  async function refresh() {
    return serial(async () => {
      const j = await ask('exp ls', 'exp_ls', 6000);
      files = (j.files || []).sort((a, b) => a.id - b.id);
      renderList();
      say(`${files.length} recording${files.length === 1 ? '' : 's'} on the stick, ${mb(j.free)} free.`);
    }).catch((e) => busyOr(e));
  }

  function busyOr(e) {
    if (e.message === 'busy') say('The stick is recording or saving. Finish the swing (press A), then press Refresh.', 'warn');
    else say(e.message, 'bad');
    log('! ' + e.message);
  }

  async function connect() {
    if (!('serial' in navigator)) { say('This browser has no Web Serial. Use Chrome or Edge on a computer.', 'bad'); return; }
    try {
      port = await navigator.serial.requestPort();
      await port.open({ baudRate: 115200, bufferSize: 1 << 16 });
      // both lines low in one request: never RTS without DTR, which resets an ESP32-S3
      await port.setSignals({ dataTerminalReady: false, requestToSend: false }).catch(() => {});
      reader = port.readable.getReader();
      writer = port.writable.getWriter();
    } catch (e) {
      port = null;
      say('Could not open the port: ' + e.message, 'bad');
      return;
    }
    $('btnConnect').textContent = 'Disconnect';
    $('conn').classList.add('on');
    $('connText').textContent = 'Connected';
    readLoop();
    try {
      const info = await serial(() => ask('exp info', 'exp_info', 4000));
      showInfo(info);
      if (info.state === 'idle') {
        const t = await serial(() => ask('exp time ' + localTime(new Date()), 'exp_time', 4000));
        log(t.ok ? `clock set: ${t.rtc}` : 'could not set the clock');
      }
    } catch (e) {
      if (e.swingMode) {
        say('The stick is in Swing mode. Double-press its side button (the larger one, opposite the power button) ' +
            'to switch to Experiment mode, then press Disconnect and Connect again.', 'bad');
      } else {
        say('The stick does not answer. Is the GolfSense firmware on it, in Experiment mode (double-press the side ' +
            'button; docs/10_experiment.md)? ' + e.message, 'bad');
      }
      renderList();
      return;
    }
    await refresh();
  }

  function disconnected() {
    port = null;
    $('btnConnect').textContent = 'Connect the stick (USB)';
    $('conn').classList.remove('on');
    $('connText').textContent = 'Not connected';
    renderList();
  }

  async function disconnect() {
    const p = port;
    try { await reader.cancel(); } catch (e) { /* closed */ }
    try { reader.releaseLock(); writer.releaseLock(); await p.close(); } catch (e) { /* closed */ }
    disconnected();
  }

  function saveBlob(bytes, name) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([bytes], { type: 'application/zip' }));
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 4000);
  }

  function zipName(d) {
    return 'golfsense_experiment_' + localTime(d).replace(/:/g, '').replace('T', '_') + '.zip';
  }

  async function download(ids) {
    if (!ids.length) { say('Nothing selected.', 'warn'); return; }
    const bar = $('progress');
    bar.hidden = false;
    const out = [{ name: 'README.txt', data: README }];
    const now = new Date();
    try {
      for (let n = 0; n < ids.length; n++) {
        const id = ids[n];
        const meta = files.find((f) => f.id === id);
        say(`Downloading #${id} (${n + 1} of ${ids.length})…`);
        const f = got.get(id) || await getFile(id, (g, b) => { bar.value = (n + g / b) / ids.length; });
        got.set(id, f);
        const r = buildFiles(f.name, f.data, { session: 'experiment_' + localTime(now).slice(0, 10), received: now });
        out.push(...r.files);
        log(`#${id}: ${r.summary.frames} IMU frames (${r.summary.lost} lost), ${r.summary.mic} mic samples` +
          (r.summary.imu_hz ? `, IMU ${r.summary.imu_hz.toFixed(1)} Hz` : '') + (r.summary.mic_hz ? `, mic ${r.summary.mic_hz.toFixed(1)} Hz` : '') +
          (meta && meta.dur_s ? `, ${meta.dur_s.toFixed(1)} s` : ''));
        bar.value = (n + 1) / ids.length;
      }
    } catch (e) {
      busyOr(e);
      bar.hidden = true;
      renderList();
      return;
    }
    saveBlob(zip(out, now), zipName(now));
    bar.hidden = true;
    renderList();
    say(`Saved ${ids.length} recording${ids.length === 1 ? '' : 's'} in ${zipName(now)} (your Downloads folder).`, 'good');
  }

  async function removeSel() {
    const ids = selected();
    if (!ids.length) { say('Nothing selected.', 'warn'); return; }
    const notGot = ids.filter((id) => !got.has(id));
    const msg = `Delete ${ids.length} recording${ids.length === 1 ? '' : 's'} from the stick? This cannot be undone.` +
      (notGot.length ? `\n\nNot downloaded yet: #${notGot.join(', #')}.` : '');
    if (!window.confirm(msg)) return;
    try {
      let removed = 0;
      const all = ids.length === files.length && notGot.length === 0;
      if (all) removed = (await serial(() => ask('exp rm all', 'exp_rm', 8000))).removed;
      else for (const id of ids) removed += (await serial(() => ask('exp rm ' + id, 'exp_rm', 4000))).removed;
      log(`deleted ${removed}`);
    } catch (e) { busyOr(e); }
    await refresh();
  }

  // convert .gsx files saved earlier (no stick needed)
  async function convertFiles(list) {
    const out = [{ name: 'README.txt', data: README }];
    const now = new Date();
    try {
      for (const f of list) {
        const r = buildFiles(f.name, new Uint8Array(await f.arrayBuffer()), { session: 'experiment', received: now });
        out.push(...r.files);
      }
    } catch (e) { say('Could not read the file: ' + e.message, 'bad'); return; }
    saveBlob(zip(out, now), zipName(now));
    say(`Converted ${list.length} file${list.length === 1 ? '' : 's'}.`, 'good');
  }

  $('btnConnect').addEventListener('click', () => (port ? disconnect() : connect()));
  $('btnRefresh').addEventListener('click', () => refresh());
  $('btnAll').addEventListener('click', () => download(files.map((f) => f.id)));
  $('btnSel').addEventListener('click', () => download(selected()));
  $('btnDel').addEventListener('click', () => removeSel());
  $('fileIn').addEventListener('change', (e) => { if (e.target.files.length) convertFiles(Array.from(e.target.files)); });
  if (!('serial' in navigator)) {
    $('btnConnect').disabled = true;
    say('This browser has no Web Serial (USB). Use Chrome or Edge on a Windows, Mac or Linux computer.', 'bad');
  }
  renderList();
})(typeof window !== 'undefined' ? window : globalThis);
