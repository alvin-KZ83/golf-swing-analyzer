'use strict';
// Raw swing export (P0, docs/06_benchmark.md §6 c; format in docs/03_interfaces.md §3.1).
// Turns a raw_begin message plus its binary payload (int16 x 6 per sample: gx gy gz ax ay az,
// raw counts, sensor axes) into the brief's CSV and a metadata JSON:
// * times come from the sample index (seq = k0 + position + samples lost in earlier gaps) and
//   the measured rate, never from the row number, so a FIFO gap does not shift later samples;
// * raw counts are kept, with clip and near-rail flags per axis;
// * nothing is interpolated, and missing values are left empty or null, never 0.
// Exposed as window.GSRawExport (classic script, no build step; also loads in Node for tests).
(function (root) {
  const CLIP = 0.999;      // the firmware's clip test: |count| >= 99.9 % of full scale (swing_core.cpp)
  const NEAR = 0.95;       // near-rail warning (brief §6.2: 95-98 %)
  // flags bits; axes in the CSV's column order
  const AXES = ['ax', 'ay', 'az', 'gx', 'gy', 'gz'];
  const BIT_GAP = 1 << 15;
  const FLAGS = {
    'bits 0-5': 'at the rail (clipped), ' + AXES.join(' ') + ': |count| >= 0.999 x full scale',
    'bits 8-13': 'near the rail, same axes: |count| >= 0.95 x full scale (clipped samples too)',
    'bit 15': 'first sample after a gap (samples lost before it)',
  };
  const HEAD = 'session_id,swing_id,seq,t_sensor_us,t_host_us,ax_raw,ay_raw,az_raw,gx_raw,gy_raw,gz_raw,flags';

  function num(v) { return typeof v === 'number' && Number.isFinite(v) ? v : null; }
  function csvField(v) {
    const s = v === null || v === undefined ? '' : String(v);
    return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }

  // meta: the raw_begin message. bytes: Uint8Array payload.
  // ctx: { session, swing (the swing record or null), hello (hello message or null), received (Date) }
  function build(meta, bytes, ctx) {
    ctx = ctx || {};
    const swing = ctx.swing || null;
    const hello = ctx.hello || null;
    const n = Math.floor(bytes.length / 12);
    const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const fs = num(meta.fs);
    const k0 = Number.isInteger(meta.k0) ? meta.k0 : null;
    const gapsKnown = Array.isArray(meta.gaps) && !(meta.gaps_more > 0);
    const gaps = Array.isArray(meta.gaps) ? meta.gaps.map((g) => [g[0], g[1]]) : [];
    // full scale in counts per axis group; the BMI270's ranges both give 32768 counts
    const gLim = num(meta.rng_g) && num(meta.lsb_g) ? meta.rng_g * meta.lsb_g : 32768;
    const aLim = num(meta.rng_a) && num(meta.lsb_a) ? meta.rng_a * meta.lsb_a : 32768;

    // a rejected motion (StickS3 lifecycle, docs/09 §5) has no swing id: "reject_<n>"
    const reject = meta.kind === 'reject';
    const sid = reject ? `reject_${meta.rid}` : meta.id;
    const rows = [HEAD];
    let lost = 0, gi = 0;
    const clipCount = AXES.map(() => ({ pos: 0, neg: 0 }));
    for (let i = 0; i < n; i++) {
      let flags = 0;
      while (gi < gaps.length && gaps[gi][0] <= i) {
        if (gaps[gi][0] === i) flags |= BIT_GAP;
        lost += gaps[gi][1];
        gi++;
      }
      const g = [0, 1, 2].map((a) => dv.getInt16(i * 12 + a * 2, true));
      const acc = [3, 4, 5].map((a) => dv.getInt16(i * 12 + a * 2, true));
      const v = acc.concat(g);  // CSV order: ax ay az gx gy gz
      for (let a = 0; a < 6; a++) {
        const lim = a < 3 ? aLim : gLim;
        const m = Math.abs(v[a]);
        if (m >= CLIP * lim) {
          flags |= 1 << a;
          if (v[a] > 0) clipCount[a].pos++; else clipCount[a].neg++;
        }
        if (m >= NEAR * lim) flags |= 1 << (8 + a);
      }
      const seq = k0 === null ? null : k0 + i + lost;
      const rel = i + lost;  // without k0, seq is relative to the window's first sample
      const t = fs ? Math.round(((seq === null ? rel : seq) * 1e6) / fs) : null;
      rows.push([csvField(ctx.session), sid, seq === null ? rel : seq, t, '', ...v, flags].join(','));
    }

    const md = {
      schema_version: 1,
      hardware: 'StickS3/BMI270',
      firmware: meta.fw || (hello && hello.fw) || null,
      firmware_commit: null,
      session_id: ctx.session || null,
      swing_id: sid,
      record_kind: meta.kind || 'swing',
      class: meta.cls || null,
      window_end: meta.end || null,
      club_id: swing ? swing.club : null,
      handedness: swing ? swing.hand : null,
      mount_id: null,
      r_sensor_head_club_m: null,
      // row i = club axis i (x face normal, y, z shaft toward the butt) in sensor axes, so
      // v_club = R v_sensor; the firmware's nominal mount (StickS3: 270 deg roll since lc-0.2)
      // unless mount_calibrated (SR-9)
      R_club_sensor: Array.isArray(meta.R_cs) && meta.R_cs.length === 9
        ? [meta.R_cs.slice(0, 3), meta.R_cs.slice(3, 6), meta.R_cs.slice(6, 9)] : null,
      mount_calibrated: typeof meta.mount_cal === 'boolean' ? meta.mount_cal : null,
      speed_lever_m: num(meta.lever),
      putt_mode: typeof meta.putt === 'boolean' ? meta.putt : null,
      acc_range_g: num(meta.rng_a),
      gyro_range_dps: num(meta.rng_g),
      requested_odr_hz: num(meta.odr_req),
      measured_odr_hz: fs,
      actual_register_config: meta.regs || null,
      calibration_id: null,
      reference_frame: 'address-relative',
      target_alignment_confirmed: false,
      ground_truth: null,
      raw: {
        n_samples: n,
        n_announced: Number.isInteger(meta.n) ? meta.n : null,
        trailing_bytes: bytes.length - 12 * n,
        k0,
        seq_is_absolute: k0 !== null,
        gaps,
        gaps_complete: gapsKnown,
        samples_lost: gaps.reduce((s, g) => s + g[1], 0),
        lsb_per_dps: num(meta.lsb_g),
        lsb_per_g: num(meta.lsb_a),
        axes: 'sensor axes, raw counts',
        time_base: 't_sensor_us = round(seq * 1e6 / measured_odr_hz); seq counts samples since the IMU ' +
          'started (boot or the end of the last bench run) and includes lost samples',
        t_host_us: 'empty: the host has no per-sample receive time (host receipt time is not sample time)',
        flags: FLAGS,
        clipped_samples: Object.fromEntries(AXES.map((a, j) => [a, clipCount[j]])),
      },
      received: ctx.received ? ctx.received.toISOString() : null,
      swing_record: swing || null,  // the swing record, or the reject record for a rejected motion
    };
    if (!gapsKnown) {
      md.raw.warning = Array.isArray(meta.gaps)
        ? 'gap list truncated by the firmware: later times may be early'
        : 'firmware sent no gap list (before P0): a gap inside the window would make later times early';
    }
    return { csv: rows.join('\n') + '\n', json: JSON.stringify(md, null, 2) + '\n', n };
  }

  root.GSRawExport = { build, HEAD, FLAGS, CLIP, NEAR };
})(typeof window !== 'undefined' ? window : globalThis);
