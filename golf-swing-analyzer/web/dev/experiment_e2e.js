'use strict';
// Browser test of web/experiment.html with a simulated stick on a fake Web Serial port
// (run by sim/tests/test_experiment.py; needs Node and Playwright):
//   node experiment_e2e.js <file.gsx> <transfer.txt> <out dir>
// The fake stick answers exp info / time / ls / get / rm like firmware/src/exp/exp_main.cpp and
// sends the transfer text in odd-sized chunks. It starts in Swing mode (every exp command answers
// {"t":"exp_mode"}, as firmware/src/main.cpp), then is switched to Experiment mode and connected
// again. Prints a JSON result; the ZIP is saved in <out dir>.
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

(async () => {
  const [gsxPath, txtPath, outDir] = process.argv.slice(2);
  const transfer = fs.readFileSync(txtPath, 'utf8');
  const bytes = fs.statSync(gsxPath).size;
  const page_url = 'file://' + path.resolve(__dirname, '..', 'experiment.html');
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ acceptDownloads: true, deviceScaleFactor: 1, viewport: { width: 900, height: 900 } });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push('pageerror: ' + e.message));
  page.on('console', (m) => { if (m.type() === 'error') errors.push('console: ' + m.text()); });
  const commands = [];
  await page.exposeFunction('__cmd', (c) => commands.push(c));
  await page.addInitScript(({ transfer, bytes }) => {
    const enc = new TextEncoder();
    let ctl = null;
    window.__stickMode = 'swing';
    let files = [{ id: 7, name: 'r0007.gsx', bytes, dur_s: 5.0, rtc_start: '2026-12-04T10:15:00', end: 'stop' }];
    const out = (s) => {  // odd chunk sizes: lines split across reads
      const u = enc.encode(s);
      for (let i = 0; i < u.length;) { const n = 1 + ((i * 7919) % 1500); ctl.enqueue(u.slice(i, i + n)); i += n; }
    };
    const reply = (cmd) => {
      window.__cmd(cmd);
      if (window.__stickMode === 'swing') {
        if (cmd.startsWith('exp')) out(JSON.stringify({ t: 'exp_mode', mode: 'swing', msg: 'double-press the side key' }) + '\n');
        return;
      }
      if (cmd === 'exp info') out(JSON.stringify({ t: 'exp_info', fw: '0.4.0-exp1', board: 'StickS3', imu_ok: true, mic_ok: true, fs_ok: true, recs: files.length, next: 8, free: 5000000, total: 6000000, rtc: '2026-12-04T10:20:00', batt_mv: 4012, batt_pct: 88, mic_vol: 191, red_ms: 1000, gap_ms: 300, max_s: 20, state: 'idle', err: '', reset: 'power on' }) + '\n');
      else if (cmd.startsWith('exp time ')) out(JSON.stringify({ t: 'exp_time', ok: true, rtc: cmd.slice(9) }) + '\n');
      else if (cmd === 'exp ls') out('exp: a log line\r\n' + JSON.stringify({ t: 'exp_ls', files, free: 5000000, total: 6000000 }) + '\r\n');
      else if (cmd === 'exp get 7') out(transfer);
      else if (cmd.startsWith('exp rm ')) { const n = files.length; files = []; out(JSON.stringify({ t: 'exp_rm', removed: n, free: 5900000 }) + '\n'); }
      else out('exp: commands: ...\n');
    };
    const makePort = () => ({  // a new one per connection (a cancelled stream cannot be read again)
      readable: new ReadableStream({ start(c) { ctl = c; } }),
      writable: new WritableStream({
        buf: '',
        write(chunk) {
          this.buf = (this.buf || '') + new TextDecoder().decode(chunk);
          let i;
          while ((i = this.buf.indexOf('\n')) >= 0) { const l = this.buf.slice(0, i); this.buf = this.buf.slice(i + 1); setTimeout(() => reply(l), 5); }
        },
      }),
      open: async () => {},
      close: async () => {},
      setSignals: async () => {},
    });
    Object.defineProperty(Navigator.prototype, 'serial', { configurable: true, get: () => ({ requestPort: async () => makePort() }) });
  }, { transfer, bytes });

  const res = { errors };
  try {
    await page.goto(page_url);
    await page.click('#btnConnect');  // the stick is in Swing mode
    await page.waitForFunction(() => /Swing mode/.test(document.getElementById('state').textContent), null, { timeout: 10000 });
    res.swingNotice = await page.textContent('#state');
    await page.click('#btnConnect');  // Disconnect
    await page.evaluate(() => { window.__stickMode = 'experiment'; });  // the side key, pressed twice
    await page.click('#btnConnect');
    await page.waitForSelector('#recBody tr', { timeout: 10000 });
    res.info = await page.textContent('#info');
    res.rows = await page.$$eval('#recBody tr', (trs) => trs.map((tr) => Array.from(tr.cells, (c) => c.textContent)));
    const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 20000 }), page.click('#btnAll')]);
    res.zipName = dl.suggestedFilename();
    await dl.saveAs(path.join(outDir, 'download.zip'));
    res.stateAfterDownload = await page.textContent('#state');
    res.rowsAfterDownload = await page.$$eval('#recBody tr', (trs) => trs.map((tr) => tr.cells[6].textContent));
    await page.screenshot({ path: path.join(outDir, 'experiment_page.png'), fullPage: true });
    page.once('dialog', (d) => { res.dialog = d.message(); d.accept(); });
    await page.click('#btnDel');
    await page.waitForSelector('#recEmpty:not([hidden])', { timeout: 10000 });
    res.stateAfterDelete = await page.textContent('#state');
  } catch (e) {
    res.failure = e.message;
  }
  res.commands = commands;
  await browser.close();
  process.stdout.write(JSON.stringify(res) + '\n');
})();
