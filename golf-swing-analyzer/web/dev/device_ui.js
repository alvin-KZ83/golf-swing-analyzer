'use strict';
// StickS3 screen layout (240 x 135 landscape). Line-for-line twin of
// firmware/src/ui.cpp: same calls, same coordinates, same strings. device.html
// runs both through the same scenarios and compares the draw-call logs (D-5).
(function () {
  const rgb = (r, g, b) => ((r & 0xf8) << 8) | ((g & 0xfc) << 3) | (b >> 3);
  const C = {
    bg: rgb(0, 0, 0), ink: rgb(255, 255, 255), dim: rgb(160, 160, 160), faint: rgb(80, 80, 80),
    good: rgb(12, 163, 12), warn: rgb(250, 178, 25), neutral: rgb(58, 58, 58), crit: rgb(208, 59, 59),
    accent: rgb(57, 135, 229), band: rgb(28, 58, 102), axis: rgb(106, 106, 106),
  };
  const TL = 'top_left', TC = 'top_center', TR = 'top_right', BL = 'baseline_left';
  const SHORT = ['In the zone', 'Slower takeaway', 'Swing through', 'Let face close', 'Hold face square'];
  const f1 = (x) => x.toFixed(1), f2 = (x) => x.toFixed(2);

  function header(g, v) {
    g.setFont('Font2');
    g.setTextDatum(TL);
    g.setTextColor(C.ink);
    g.drawString(v.club, 4, 1);
    let x = 4 + g.textWidth(v.club) + 6;
    if (v.putt && v.club !== 'Putter') {  // putt mode forced on another club
      g.setTextColor(C.accent);
      g.drawString('PUTT', x, 1);
      x += g.textWidth('PUTT') + 6;
    }
    if (v.fb) {
      g.setTextColor(C.dim);
      g.drawString(v.fb === 1 ? 'LEARN' : 'SELF', x, 1);
    }
    g.setTextDatum(TR);
    let r = 236;
    if (v.batt >= 0) {
      const s = `${v.batt}%`;
      g.setTextColor(v.batt < 20 ? C.warn : C.ink);
      g.drawString(s, r, 1);
      r -= g.textWidth(s) + 6;
    }
    const b = v.ble ? 'BLE' : 'no BLE';
    g.setTextColor(v.ble ? C.accent : C.dim);
    g.drawString(b, r, 1);
    r -= g.textWidth(b) + 8;
    g.fillCircle(r - 4, 9, 4, v.cap === 1 ? C.good : v.cap === 2 ? C.warn : v.cap === 3 ? C.crit : C.faint);
    g.drawFastHLine(0, 18, 240, C.faint);
  }

  // Verdict bar: status colour + icon + words (never colour alone, UX-1).
  // kind 0 neutral, 1 good, 2 warning, 3 critical
  function bar(g, kind, text) {
    const fill = [C.neutral, C.good, C.warn, C.crit][kind];
    g.fillRoundRect(2, 21, 236, 32, 6, fill);
    g.fillCircle(19, 37, 11, C.bg);
    if (kind === 1) {
      g.drawWideLine(13, 37, 17, 42, 2, C.good);
      g.drawWideLine(17, 42, 25, 31, 2, C.good);
    } else if (kind === 2 || kind === 3) {
      g.fillRect(17, 29, 4, 10, fill);
      g.fillRect(17, 42, 4, 4, fill);
    } else {
      g.fillCircle(19, 37, 3, C.ink);
    }
    g.setFont('FreeSansBold12pt7b');
    g.setTextDatum(BL);
    g.setTextColor(kind === 1 || kind === 2 ? C.bg : C.ink);
    g.drawString(text, 36, 45);
  }

  function plusMinus(g, x, y, c) {  // ± drawn as lines (not in the fonts); 9 x 11 px
    g.drawFastHLine(x, y + 4, 9, c);
    g.drawFastVLine(x + 4, y, 9, c);
    g.drawFastHLine(x, y + 10, 9, c);
  }
  function degree(g, x, y, c) { g.drawCircle(x + 2, y + 2, 2, c); }

  // value in Font4 + unit in Font2 on the same baseline; returns the end x
  function valueUnit(g, val, unit, x, y, cv) {
    g.setFont('Font4');
    g.setTextDatum(TL);
    g.setTextColor(cv);
    g.drawString(val, x, y);
    let e = x + g.textWidth(val);
    if (unit) {
      g.setFont('Font2');
      g.setTextColor(C.dim);
      g.drawString(unit, e + 3, y + 6);
      e += 3 + g.textWidth(unit);
    }
    return e;
  }
  function face(g, deg, x, y, cv) {  // "1.2° open"
    g.setFont('Font4');
    g.setTextDatum(TL);
    g.setTextColor(cv);
    const s = f1(Math.abs(deg));
    g.drawString(s, x, y);
    const e = x + g.textWidth(s);
    degree(g, e + 1, y + 2, cv);
    g.setFont('Font2');
    g.setTextColor(C.dim);
    g.drawString(deg >= 0 ? 'open' : 'closed', e + 11, y + 6);
  }

  function gauge(g, v, values, current) {
    const T = v.putt ? 2 : 3, span = v.putt ? 0.45 : 0.7, x0 = 6, x1 = 188, y = 117;
    const X = (r) => x0 + Math.round((Math.min(T + span, Math.max(T - span, r)) - (T - span)) / (2 * span) * (x1 - x0));
    g.drawFastHLine(x0, y, x1 - x0, C.axis);
    g.fillRoundRect(X(T - v.tw), y - 8, X(T + v.tw) - X(T - v.tw), 17, 4, C.band);
    g.drawFastVLine(X(T), y - 9, 19, C.axis);
    for (const r of values) {
      g.fillCircle(X(r), y, 4, C.bg);
      g.fillCircle(X(r), y, 3, C.dim);
    }
    if (current !== null) {
      g.fillCircle(X(current), y, 6, C.bg);
      g.fillCircle(X(current), y, 5, C.ink);
    }
  }

  function tempo(g, ratio) {
    g.setFont('Font7');
    g.setTextDatum(TL);
    g.setTextColor(C.ink);
    const s = f1(Math.min(9.9, ratio));
    g.drawString(s, 4, 57);
    const e = 4 + g.textWidth(s);
    g.setFont('Font4');
    g.drawString(': 1', e + 3, 85);
  }

  function faceSpread(g, mean, sd, x, y) {  // "1.1° ± 2.3°" in Font4
    g.setFont('Font4');
    g.setTextColor(C.ink);
    const s = f1(mean);
    g.drawString(s, x, y);
    const e = x + g.textWidth(s);
    degree(g, e + 1, y + 2, C.ink);
    plusMinus(g, e + 10, y + 5, C.dim);
    const s2 = f1(sd);
    g.drawString(s2, e + 24, y);
    degree(g, e + 24 + g.textWidth(s2) + 1, y + 2, C.ink);
  }

  function live(g, v) {
    if (v.lc && v.cap === 3) {  // manual recording (docs/09 §5 B)
      bar(g, 0, 'Recording');
      g.setFont('Font7');
      g.setTextDatum(TC);
      g.setTextColor(C.ink);
      g.drawString(`${v.recs}`, 120, 60);
      g.setFont('Font2');
      g.setTextColor(C.dim);
      g.drawString('seconds left', 120, 114);
      return;
    }
    if (v.rej) {  // the last motion was not a swing, and why (docs/09 §5 A)
      bar(g, 2, 'No swing');
      g.setFont('Font4');
      g.setTextDatum(TL);
      g.setTextColor(C.ink);
      g.drawString(v.note, 6, 60);
      g.setFont('Font2');
      g.setTextColor(C.dim);
      if (v.why1) g.drawString(v.why1, 6, 92);
      if (v.why2) g.drawString(v.why2, 6, 110);
      return;
    }
    if (!v.has) {
      if (v.lc) bar(g, 0, v.cap === 2 ? 'Swinging' : v.cap === 4 ? 'Hold still' : 'Ready');
      else bar(g, 0, v.cap === 1 ? 'Ready' : v.cap === 2 ? 'Swinging' : 'Hold still');
      g.setFont('Font4');
      g.setTextDatum(TC);
      g.setTextColor(C.ink);
      g.drawString('GolfSense', 120, 62);
      g.setFont('Font2');
      g.setTextColor(C.dim);
      g.drawString(v.lc ? 'Address the ball and swing.' : 'Address the ball, hold still 1 s.', 120, 94);
      g.drawString(v.lc ? 'A short pause first helps.' : 'Every swing is recorded.', 120, 110);
      return;
    }
    if (v.part) {  // partial swing: no verdict, not in the statistics (docs/09 §5 D)
      bar(g, 0, 'Partial swing');
      if (v.fb !== 1) tempo(g, v.ratio);  // learning mode: no per-swing numbers (L1)
      g.setFont('Font2');
      g.setTextDatum(TL);
      g.setTextColor(C.dim);
      g.drawString('not counted in', 128, 64);
      g.drawString('zones or session', 128, 82);
      return;
    }
    if (v.prompt) {  // self-check: feel first (L3)
      bar(g, 0, 'How did it feel?');
      g.setFont('Font2');
      g.setTextDatum(TL);
      g.setTextColor(C.dim);
      g.drawString('front key', 10, 66);
      g.drawString('side key', 10, 100);
      g.setFont('Font4');
      g.setTextColor(C.good);
      g.drawString('good', 84, 60);
      g.setTextColor(C.warn);
      g.drawString('off', 84, 94);
      g.setTextDatum(TR);
      g.setTextColor(C.dim);
      g.drawString(`${v.left}`, 222, 76);
      g.setFont('Font2');
      g.drawString('s', 234, 82);
      return;
    }
    if (v.fb === 1 && v.setk > 0 && v.setk < 5) {  // learning: no per-swing result (L1)
      bar(g, 0, `Swing ${v.setk} of 5`);
      g.setFont('Font4');
      g.setTextDatum(TC);
      g.setTextColor(C.ink);
      g.drawString('Feel the swing', 120, 62);
      g.setFont('Font2');
      g.setTextColor(C.dim);
      g.drawString('summary after 5 swings', 120, 92);
      for (let i = 0; i < 5; i++) {
        const cx = 84 + i * 18;
        if (i < v.setk) g.fillCircle(cx, 120, 5, C.dim);
        else g.drawCircle(cx, 120, 5, C.faint);
      }
      return;
    }
    if (v.fb === 1 && v.setk === 5) {  // learning: set summary
      bar(g, v.seth >= 3 ? 1 : 2, `${v.seth} of 5 in zone`);
      g.setFont('Font2');
      g.setTextDatum(TL);
      g.setTextColor(C.dim);
      g.drawString('tempo', 6, 64);
      g.drawString('face', 6, 90);
      const e = valueUnit(g, f2(v.setm), null, 56, 58, C.ink);
      plusMinus(g, e + 5, 63, C.dim);
      valueUnit(g, f2(v.sets), null, e + 19, 58, C.ink);
      if (v.impact) faceSpread(g, v.setfm, v.setfs, 56, 84);
      gauge(g, v, v.rec, null);
      return;
    }
    // every swing, or self-check after the answer
    bar(g, v.inz ? 1 : 2, SHORT[v.cue]);
    tempo(g, v.ratio);
    const cv = v.conf >= 2 ? C.dim : C.ink;
    if (v.fb === 2 && v.feel >= 0) {
      g.setFont('Font2');
      g.setTextDatum(TL);
      g.setTextColor(C.dim);
      g.drawString('feel', 128, 64);
      g.setFont('Font4');
      g.setTextColor(v.feel ? C.good : C.warn);
      g.drawString(v.feel ? 'match' : 'differs', 158, 58);
    } else if (!v.putt && v.impact) {
      valueUnit(g, (v.conf >= 2 ? '~' : '') + Math.round(v.mph), 'mph', 128, 58, cv);
    } else if (!v.impact) {
      g.setFont('Font2');
      g.setTextDatum(TL);
      g.setTextColor(C.dim);
      g.drawString('practice swing', 128, 64);
    }
    if (v.impact) face(g, v.face, 128, 84, cv);
    else {
      g.setFont('Font2');
      g.setTextDatum(TL);
      g.setTextColor(C.dim);
      g.drawString('tempo only', 128, 90);
    }
    gauge(g, v, v.rec, v.ratio);
    g.setFont('Font4');
    g.setTextDatum(TL);
    g.setTextColor(C.ink);
    const h = `${v.hits}`;
    g.drawString(h, 202, 104);
    const e = 202 + g.textWidth(h);  // measured in Font4, before the font changes
    g.setFont('Font2');
    g.setTextColor(C.dim);
    g.drawString(`/${v.n10}`, e + 1, 110);
  }

  function session(g, v) {
    g.setFont('Font4');
    g.setTextDatum(TL);
    g.setTextColor(C.ink);
    g.drawString('Session', 6, 23);
    g.setFont('Font2');
    g.setTextColor(C.dim);
    g.drawString(`${v.n} swings`, 100, 29);
    if (!v.n) {
      g.drawString('No swings with this club yet.', 6, 64);
      return;
    }
    g.drawString('in zone', 6, 60);
    g.drawString('tempo', 6, 86);
    g.drawString(v.putt ? 'face' : 'speed', 6, 112);
    let e = valueUnit(g, `${v.nin}/${v.n}`, null, 64, 54, C.ink);
    if (v.best >= 2) {
      g.setFont('Font2');
      g.setTextColor(C.dim);
      g.drawString(`best run ${v.best}`, e + 8, 60);
    }
    e = valueUnit(g, f2(v.rm), null, 64, 80, C.ink);
    plusMinus(g, e + 5, 85, C.dim);
    valueUnit(g, f2(v.rs), null, e + 19, 80, C.ink);
    if (v.putt) {
      faceSpread(g, v.fm, v.fs, 64, 106);
    } else {
      e = valueUnit(g, `${Math.round(v.sm)}`, null, 64, 106, C.ink);
      plusMinus(g, e + 5, 111, C.dim);
      valueUnit(g, f1(v.ss), 'mph', e + 19, 106, C.ink);
    }
  }

  function message(g, v, kind, title) {
    bar(g, kind, title);
    g.setFont('Font2');
    g.setTextDatum(TL);
    g.setTextColor(C.ink);
    g.drawString(v.l1, 6, 64);
    g.drawString(v.l2, 6, 86);
  }

  function draw(g, v) {
    g.fillScreen(C.bg);
    header(g, v);
    if (v.screen === 'live') live(g, v);
    else if (v.screen === 'session') session(g, v);
    else if (v.screen === 'calib') message(g, v, 0, 'Calibration');
    else message(g, v, 3, 'Error');
    g.pushSprite(0, 0);
  }

  window.DeviceUI = { draw, C, SHORT, rgb };
})();
