'use strict';
// Zone feedback logic (docs/04_presentation_design.md section 4).
// Twin of firmware/lib/swing_core/feedback.cpp: keep the two identical (UX-11).
// Exposed as window.GSFeedback (classic script, no build step).
//
// v0.3 "coverage zones": after each swing, each zone's half-width is set to the value
// that would have covered a share q of the club's last 10 swings on that metric
// (q = sqrt(0.65): about 65 % of swings land inside both zones). The zone follows the
// golfer's own spread: it narrows as they get consistent and opens on a bad day.
// Chosen with sim/study_feedback.py (120 simulated learners, full sensor chain, UX-3).
(function (root) {
  // target, starting half-width, min, max. Start at the widest zone (w0 = max).
  const SPEC = {
    full: { tempo: [3.0, 0.60, 0.10, 0.60], face: [0.0, 9.0, 1.5, 9.0] },
    putt: { tempo: [2.0, 0.45, 0.08, 0.45], face: [0.0, 4.5, 0.8, 4.5] },
  };
  const ADAPT = { window: 10, minN: 5, q: 0.806 };
  const CUES = {
    in_zone: 'In the zone',
    tempo_low: 'Smoother, slower takeaway',
    tempo_high: 'Swing through without pausing',
    face_open: 'Let the clubface close through impact',
    face_closed: 'Hold the clubface square longer',
  };
  // the device's wording: same cue, fits the 240 px verdict bar
  const CUES_SHORT = {
    in_zone: 'In the zone',
    tempo_low: 'Slower takeaway',
    tempo_high: 'Swing through',
    face_open: 'Let face close',
    face_closed: 'Hold face square',
  };

  function initState(kind) {
    const s = SPEC[kind];
    return { kind, tempoW: s.tempo[1], faceW: s.face[1], errT: [], errF: [], count: 0 };
  }

  // Judge one swing against the current zones (one message per swing, UX-2).
  function judge(state, ratio, face, impact) {
    const s = SPEC[state.kind];
    const tErr = Math.abs(ratio - s.tempo[0]);
    const tempoIn = tErr <= state.tempoW;
    const faceJudged = !!impact;
    const fErr = Math.abs(face - s.face[0]);
    const faceIn = !faceJudged || fErr <= state.faceW;
    let cue = 'in_zone';
    if (!(tempoIn && faceIn)) {
      const dt = tempoIn ? 0 : tErr / state.tempoW;
      const df = faceIn ? 0 : fErr / state.faceW;
      if (dt >= df) cue = ratio < s.tempo[0] ? 'tempo_low' : 'tempo_high';
      else cue = face > s.face[0] ? 'face_open' : 'face_closed';
    }
    return { inZone: tempoIn && faceIn, tempoIn, faceIn, faceJudged, cue, text: CUES[cue], short: CUES_SHORT[cue], tErr, fErr };
  }

  function push(h, x) { h.push(x); if (h.length > ADAPT.window) h.shift(); }
  const clamp = (w, lim) => Math.min(lim[3], Math.max(lim[2], w));
  // Width that covers a share q of the next swing: order statistic of rank q (n + 1),
  // interpolated. Same arithmetic as coverWidth() in feedback.cpp.
  function coverWidth(errs, q) {
    const x = errs.slice().sort((a, b) => a - b);
    const n = x.length;
    const r = q * (n + 1);
    if (r <= 1) return x[0];
    if (r >= n) return x[n - 1];
    const k = Math.floor(r);
    return x[k - 1] + (r - k) * (x[k] - x[k - 1]);
  }

  // Learn from the verdict's errors and set the zones for the next swing (UX-3).
  function update(state, v) {
    const s = SPEC[state.kind];
    state.count++;
    push(state.errT, v.tErr);
    if (v.faceJudged) push(state.errF, v.fErr);
    if (state.errT.length >= ADAPT.minN) state.tempoW = clamp(coverWidth(state.errT, ADAPT.q), s.tempo);
    if (state.errF.length >= ADAPT.minN) state.faceW = clamp(coverWidth(state.errF, ADAPT.q), s.face);
    return state;
  }

  function kindOf(rec) { return rec.club === 'putter' || rec.mode === 'putt' ? 'putt' : 'full'; }

  root.GSFeedback = { SPEC, ADAPT, CUES, CUES_SHORT, initState, judge, update, kindOf };
})(typeof window !== 'undefined' ? window : globalThis);
