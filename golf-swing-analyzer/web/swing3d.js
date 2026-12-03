'use strict';
// 3D view of one swing (docs/09 step F): the club's orientation from the sensor's club trace
// ({"t":"trace"}, docs/03 §5.2), drawn on a canvas with no library (works offline).
// Orientation only: the hands are held still, so the head path is the club turning about the
// hands. It shows the swing plane, the club's turn and where the face points, not the real path
// of the clubhead (the sensor cannot track position: brief §9.3 tier 2).
// World frame of the trace: X = toward the target (face at address), Z = up, Y = Z x X.
window.GSSwing3D = (() => {
  const DIST = 4.5;          // m, camera distance (mild perspective)
  const GRIP = 0.09;         // m, grip end above the hands
  const SPEED = 0.35;        // replay speed (slow motion)
  const VIEWS = {
    face: { label: 'Face-on' },
    dtl: { label: 'Down the line' },
    top: { label: 'Overhead' },
  };

  // ---------------------------------------------------------------- data
  // trace: {t0, dt, n, q: base64 of int16 LE w x y z (x 32767)} -> Float32Array of unit quaternions
  function decode(trace) {
    const bin = atob(trace.q);
    const n = Math.min(trace.n, Math.floor(bin.length / 8));
    const q = new Float32Array(n * 4);
    for (let i = 0; i < n * 4; i++) {
      let v = bin.charCodeAt(2 * i) | (bin.charCodeAt(2 * i + 1) << 8);
      if (v > 32767) v -= 65536;
      q[i] = v / 32767;
    }
    for (let j = 0; j < n; j++) {
      const o = 4 * j, m = Math.hypot(q[o], q[o + 1], q[o + 2], q[o + 3]) || 1;
      for (let a = 0; a < 4; a++) q[o + a] /= m;
    }
    return { t0: trace.t0, dt: trace.dt, n, q };
  }
  // club axes in the world from quaternion j: face normal (club x) and shaft toward the butt (club z)
  function axes(q, j) {
    const w = q[4 * j], x = q[4 * j + 1], y = q[4 * j + 2], z = q[4 * j + 3];
    return {
      face: [1 - 2 * (y * y + z * z), 2 * (x * y + w * z), 2 * (x * z - w * y)],
      shaft: [2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)],
    };
  }
  // Scene in metres, hands at the origin. L: hands to the clubhead.
  function geometry(dec, L) {
    const n = dec.n;
    const head = new Float32Array(n * 3), butt = new Float32Array(n * 3), face = new Float32Array(n * 3);
    for (let j = 0; j < n; j++) {
      const a = axes(dec.q, j);
      for (let k = 0; k < 3; k++) {
        head[3 * j + k] = -L * a.shaft[k];
        butt[3 * j + k] = GRIP * a.shaft[k];
        face[3 * j + k] = a.face[k];
      }
    }
    const ball = [head[0], head[1], head[2]];
    let away = [ball[0], ball[1], 0];                 // from the golfer toward the ball, level
    const m = Math.hypot(away[0], away[1]) || 1;
    away = [away[0] / m, away[1] / m, 0];
    return { n, head, butt, face, ball, away, ground: ball[2] };
  }
  // index of time t (s, trace time base), clamped
  function indexAt(dec, t) {
    return Math.max(0, Math.min(dec.n - 1, Math.round((t - dec.t0) / dec.dt)));
  }

  // ---------------------------------------------------------------- camera
  function camera(view, g) {
    const yawFace = Math.atan2(g.away[1], g.away[0]);   // camera on the ball side, facing the golfer
    if (view === 'dtl') return { yaw: Math.PI, pitch: 10 * Math.PI / 180 };  // behind, looking at the target
    if (view === 'top') return { yaw: yawFace, pitch: 84 * Math.PI / 180 };
    return { yaw: yawFace, pitch: 6 * Math.PI / 180 };
  }
  function basis(cam, center) {
    const cp = Math.cos(cam.pitch), sp = Math.sin(cam.pitch), cy = Math.cos(cam.yaw), sy = Math.sin(cam.yaw);
    const dir = [cp * cy, cp * sy, sp];
    const pos = [center[0] + DIST * dir[0], center[1] + DIST * dir[1], center[2] + DIST * dir[2]];
    const f = [-dir[0], -dir[1], -dir[2]];
    const r = [-sy, cy, 0];                               // = f x Z, normalised (any pitch)
    const u = [r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0]];
    return { pos, f, r, u };
  }
  function project(b, p) {
    const d0 = p[0] - b.pos[0], d1 = p[1] - b.pos[1], d2 = p[2] - b.pos[2];
    const z = Math.max(0.2, d0 * b.f[0] + d1 * b.f[1] + d2 * b.f[2]);
    const k = DIST / z;
    return [k * (d0 * b.r[0] + d1 * b.r[1] + d2 * b.r[2]), k * (d0 * b.u[0] + d1 * b.u[1] + d2 * b.u[2]), z];
  }

  // ---------------------------------------------------------------- view widget
  function create(root, opts = {}) {
    root.innerHTML = `
      <div class="s3-tools row">
        <div class="seg" role="group" aria-label="Camera">
          ${Object.entries(VIEWS).map(([k, v]) => `<button data-view="${k}" aria-pressed="false">${v.label}</button>`).join('')}
        </div>
      </div>
      <canvas class="s3-canvas" role="img" aria-label="3D view of the swing"></canvas>
      <div class="s3-scrub row"><button class="s3-play">Replay</button>
        <input type="range" class="s3-slider" min="0" max="0" value="0" aria-label="Moment of the swing"></div>
      <div class="s3-time muted"></div>
      <div class="s3-legend"></div>
      <p class="s3-note sub"></p>`;
    const cv = root.querySelector('.s3-canvas'), slider = root.querySelector('.s3-slider');
    const timeEl = root.querySelector('.s3-time'), noteEl = root.querySelector('.s3-note');
    const legend = root.querySelector('.s3-legend'), btnPlay = root.querySelector('.s3-play');
    const st = { dec: null, g: null, ev: null, view: 'face', cam: null, fit: null, cur: 0, anim: 0, key: null };

    function colours() {
      const cs = getComputedStyle(document.documentElement);
      const v = (n, d) => (cs.getPropertyValue(n) || d).trim() || d;
      return { ink: v('--ink', '#0b0b0b'), ink2: v('--ink-2', '#52514e'), muted: v('--muted', '#898781'),
        text3: v('--text-3', '#6b6a66'), grid: v('--grid', '#e1e0d9'), axis: v('--axis', '#c3c2b7'),
        series: v('--series', '#2a78d6'), crit: v('--critical', '#d03b3b'), surface: v('--surface', '#fcfcfb') };
    }
    function phaseOf(j) {
      const e = st.ev;
      if (j <= e.top) return 'back';
      if (j <= e.end) return 'down';
      return 'follow';
    }
    function center() {
      const g = st.g;
      let lo = [0, 0, 0], hi = [0, 0, 0];
      for (let j = 0; j < g.n; j++)
        for (let k = 0; k < 3; k++) {
          lo[k] = Math.min(lo[k], g.head[3 * j + k]);
          hi[k] = Math.max(hi[k], g.head[3 * j + k]);
        }
      return [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2];
    }
    function sceneBounds(b) {
      const g = st.g;
      let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
      const add = (p) => {
        const s = project(b, p);
        x0 = Math.min(x0, s[0]); x1 = Math.max(x1, s[0]); y0 = Math.min(y0, s[1]); y1 = Math.max(y1, s[1]);
      };
      for (let j = 0; j < g.n; j += 2) add([g.head[3 * j], g.head[3 * j + 1], g.head[3 * j + 2]]);
      add(g.ball);
      if (st.big) add([0, 0, 0]);   // putts: fit the stroke, let the shaft run off the top
      return { x0, x1, y0, y1 };
    }
    function size() {
      const w = Math.max(200, root.clientWidth || 320);
      const h = Math.round(Math.min(380, Math.max(220, w * 0.78)));
      const dpr = window.devicePixelRatio || 1;
      if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
        cv.width = Math.round(w * dpr);
        cv.height = Math.round(h * dpr);
        cv.style.width = w + 'px';
        cv.style.height = h + 'px';
      }
      return { w, h, dpr };
    }
    function fitView() {
      const { w, h } = size();
      const b = basis(st.cam, st.ctr);
      const bb = sceneBounds(b);
      const pad = 26;
      const s = Math.min((w - 2 * pad) / Math.max(0.05, bb.x1 - bb.x0), (h - 2 * pad - 14) / Math.max(0.05, bb.y1 - bb.y0));
      st.fit = { s, ox: w / 2 - s * (bb.x0 + bb.x1) / 2, oy: (h + 14) / 2 + s * (bb.y0 + bb.y1) / 2 };
    }
    function setView(v) {
      st.view = v;
      root.querySelectorAll('[data-view]').forEach((x) => x.setAttribute('aria-pressed', String(x.dataset.view === v)));
      if (!st.g) return;
      st.cam = camera(v, st.g);
      fitView();
      draw();
    }

    function draw() {
      if (!st.g) return;
      const { w, h, dpr } = size();
      const c = cv.getContext('2d');
      const C = colours();
      c.setTransform(dpr, 0, 0, dpr, 0, 0);
      c.clearRect(0, 0, w, h);
      const b = basis(st.cam, st.ctr);
      const P = (p) => {
        const s = project(b, p);
        return [st.fit.ox + st.fit.s * s[0], st.fit.oy - st.fit.s * s[1]];
      };
      const g = st.g;
      const line = (a, z, col, wd, dash) => {
        c.beginPath(); c.strokeStyle = col; c.lineWidth = wd; c.setLineDash(dash || []);
        c.moveTo(a[0], a[1]); c.lineTo(z[0], z[1]); c.stroke(); c.setLineDash([]);
      };
      // ground grid around the ball (along the target line u and toward the golfer v), target line
      const gz = g.ground, v = [-g.away[0], -g.away[1]];
      const at = (a, o) => P([g.ball[0] + a + o * v[0], g.ball[1] + o * v[1], gz]);
      const ext = 1.4, step = 0.35, near = -0.35;
      for (let o = near; o <= ext + 1e-6; o += step) line(at(-ext, o), at(ext, o), C.grid, 1);
      for (let a = -ext; a <= ext + 1e-6; a += step) line(at(a, near), at(a, ext), C.grid, 1);
      const t0 = P([g.ball[0] - 0.4, g.ball[1], gz]), t1 = P([g.ball[0] + 1.5, g.ball[1], gz]);
      line(t0, t1, C.axis, 1.5, [5, 4]);
      const ang = Math.atan2(t1[1] - t0[1], t1[0] - t0[0]);
      c.beginPath(); c.fillStyle = C.axis;
      c.moveTo(t1[0], t1[1]);
      c.lineTo(t1[0] - 9 * Math.cos(ang - 0.4), t1[1] - 9 * Math.sin(ang - 0.4));
      c.lineTo(t1[0] - 9 * Math.cos(ang + 0.4), t1[1] - 9 * Math.sin(ang + 0.4));
      c.fill();
      c.font = '11px system-ui, sans-serif'; c.fillStyle = C.text3; c.textAlign = 'center';
      c.fillText('target', t1[0] + 16 * Math.cos(ang), t1[1] + 16 * Math.sin(ang) + 4);

      // ball
      const pb = P(g.ball);
      c.beginPath(); c.fillStyle = C.surface; c.strokeStyle = C.ink2; c.lineWidth = 1.2;
      c.arc(pb[0], pb[1], 4, 0, 2 * Math.PI); c.fill(); c.stroke();

      // head path by phase: follow-through faint, downswing strong, then the backswing dashed on
      // top (the downswing retraces it, so it would hide under it)
      const seg = (ph, colr, wd, a, dash) => {
        c.globalAlpha = a;
        for (let j = 1; j < g.n; j++) {
          if (phaseOf(j) !== ph) continue;
          line(P([g.head[3 * j - 3], g.head[3 * j - 2], g.head[3 * j - 1]]),
            P([g.head[3 * j], g.head[3 * j + 1], g.head[3 * j + 2]]), colr, wd, dash);
        }
        c.globalAlpha = 1;
      };
      seg('follow', C.series, 2, 0.35);
      seg('down', C.series, 3.5, 1);
      seg('back', C.ink2, 1.6, 1, [5, 4]);

      // the club at a moment: shaft from the grip end to the head, face direction at the head
      const club = (j, colr, wd, faceToo) => {
        const hd = [g.head[3 * j], g.head[3 * j + 1], g.head[3 * j + 2]];
        line(P([g.butt[3 * j], g.butt[3 * j + 1], g.butt[3 * j + 2]]), P(hd), colr, wd);
        if (faceToo) {
          const fl = st.big ? 0.16 : 0.07;  // m
          const fe = [hd[0] + fl * g.face[3 * j], hd[1] + fl * g.face[3 * j + 1], hd[2] + fl * g.face[3 * j + 2]];
          line(P(hd), P(fe), C.crit, 2.5);
        }
        const ph = P(hd);
        c.beginPath(); c.fillStyle = colr; c.arc(ph[0], ph[1], wd + 1, 0, 2 * Math.PI); c.fill();
        return ph;
      };
      const label = (p, text) => {
        c.font = '11px system-ui, sans-serif'; c.fillStyle = C.text3; c.textAlign = 'left';
        c.fillText(text, p[0] + 7, p[1] - 6);
      };
      c.globalAlpha = 0.45;
      const pTop = club(st.ev.top, C.ink2, 1.2, false);
      c.globalAlpha = 1;
      label(pTop, 'top');
      if (st.ev.endKind) label(P([g.head[3 * st.ev.end], g.head[3 * st.ev.end + 1], g.head[3 * st.ev.end + 2]]), st.ev.endKind);
      club(st.cur, C.ink, 2.5, true);
      const ph = P([0, 0, 0]);
      c.beginPath(); c.fillStyle = C.ink2; c.arc(ph[0], ph[1], 4.5, 0, 2 * Math.PI); c.fill();
      label(ph, 'hands (held still)');
      timeLabel();
    }

    function timeLabel() {
      const e = st.ev, j = st.cur;
      const ref = e.endKind ? e.end : e.top;
      const dt = (j - ref) * st.dec.dt;
      const what = { back: 'backswing', down: 'downswing', follow: 'follow-through' }[phaseOf(j)];
      const at = j === e.top ? 'top' : (e.endKind && j === e.end ? e.endKind : null);
      timeEl.textContent = at ? at : `${what}, ${dt >= 0 ? '+' : '−'}${Math.abs(dt).toFixed(2)} s from ${e.endKind || 'top'}`;
      slider.value = String(j);
    }

    function stop() {
      if (st.anim) cancelAnimationFrame(st.anim);
      st.anim = 0;
      btnPlay.textContent = 'Replay';
    }
    function play() {
      if (!st.g) return;
      if (st.anim) { stop(); return; }
      const t0 = performance.now();
      btnPlay.textContent = 'Stop';
      const tick = (now) => {
        const j = Math.floor((now - t0) / 1000 * SPEED / st.dec.dt);
        st.cur = Math.min(st.g.n - 1, j);
        draw();
        if (j >= st.g.n - 1) { stop(); return; }
        st.anim = requestAnimationFrame(tick);
      };
      st.anim = requestAnimationFrame(tick);
    }

    // drag to turn the view: sideways = around the vertical, up/down = height (mouse and pen;
    // on touch only sideways, so the page still scrolls)
    let drag = null;
    cv.addEventListener('pointerdown', (e) => {
      if (!st.g) return;
      drag = { x: e.clientX, y: e.clientY, yaw: st.cam.yaw, pitch: st.cam.pitch, touch: e.pointerType === 'touch' };
      cv.setPointerCapture(e.pointerId);
    });
    cv.addEventListener('pointermove', (e) => {
      if (!drag) return;
      st.cam.yaw = drag.yaw - (e.clientX - drag.x) * 0.01;
      if (!drag.touch) st.cam.pitch = Math.max(-0.1, Math.min(1.5, drag.pitch + (e.clientY - drag.y) * 0.01));
      root.querySelectorAll('[data-view]').forEach((x) => x.setAttribute('aria-pressed', 'false'));
      draw();
    });
    const endDrag = () => { drag = null; };
    cv.addEventListener('pointerup', endDrag);
    cv.addEventListener('pointercancel', endDrag);
    root.querySelectorAll('[data-view]').forEach((x) => x.addEventListener('click', () => setView(x.dataset.view)));
    btnPlay.addEventListener('click', play);
    slider.addEventListener('input', () => { stop(); st.cur = Number(slider.value); draw(); });

    return {
      // swing: {trace, ev: {top, end, endKind ('impact' | 'passage' | null)} in s on the trace's time
      // base, hth: hands to head (m), key: a stable id (same key: keep the view and the moment)}
      show(swing) {
        if (swing.key === st.key && st.g) { fitView(); draw(); return; }  // e.g. a resize
        stop();
        st.key = swing.key;
        st.dec = decode(swing.trace);
        st.g = geometry(st.dec, swing.hth);
        const top = indexAt(st.dec, swing.ev.top);
        const end = swing.ev.end != null ? indexAt(st.dec, swing.ev.end) : top;
        st.ev = { top, end: Math.max(end, top), endKind: swing.ev.end != null ? swing.ev.endKind : null };
        st.cur = st.ev.end;
        st.ctr = center();
        const span = (k) => { let lo = Infinity, hi = -Infinity;
          for (let j = 0; j < st.g.n; j++) { lo = Math.min(lo, st.g.head[3 * j + k]); hi = Math.max(hi, st.g.head[3 * j + k]); }
          return hi - lo; };
        st.big = Math.max(span(0), span(1), span(2)) > 0.6;
        if (!st.big) st.ctr = [st.g.ball[0], st.g.ball[1], st.g.ball[2] + 0.05];
        slider.max = String(st.g.n - 1);
        noteEl.textContent = opts.note || '';
        legend.innerHTML = '<span class="s3-key"><i class="dash"></i>backswing</span>'
          + '<span class="s3-key"><i style="background:var(--series)"></i>downswing</span>'
          + '<span class="s3-key"><i style="background:var(--series);opacity:.35"></i>follow-through</span>'
          + '<span class="s3-key"><i style="background:var(--critical)"></i>face points</span>';
        root.classList.remove('s3-empty');
        setView(st.view);
      },
      empty(text) {
        stop();
        st.g = null;
        st.key = null;
        root.classList.add('s3-empty');
        noteEl.textContent = text;
        legend.innerHTML = '';
        timeEl.textContent = '';
        const c = cv.getContext('2d');
        c.clearRect(0, 0, cv.width, cv.height);
      },
      redraw() { if (st.g) { fitView(); draw(); } },
      state: st, setView, play, stop,
    };
  }

  return { decode, geometry, indexAt, create };
})();
