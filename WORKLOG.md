# Work log: the hand-off file (rules in CLAUDE.md)

Updated: 2026-12-03, cloud session. **Current task: none running. The 3D view of the swing (docs/09
step F) is done and a new bin with it and the reset fix was sent; waiting on the user's test.**
The user's requests (2026-12-03): "I want the 3d view of the swing to be shown below the current
swing tempo analysis section. Also, provide me the new bin first"; then "after each swing the stick
resets". Scope: StickS3 + app (Parts 1–2); `p3` keeps its behaviour.

## 3D view: done (orientation only: club turning about still hands, brief §9.3 tier 2)
- [x] 3D-1 Python `club_trace()` + `sim/tests/test_club_trace.py` (12). `0d5fa78`.
- [x] 3D-2 C++ `Analyzer::clubTrace`; `compare_lifecycle.py` ALL MATCH double + float. `b604bcd`.
- [x] 3D-3 Firmware: `{"t":"trace","id","t0","dt","n","q"}` after each swing record. `850d662`.
- [x] 3D-4 App: "Swing in 3D" card under the verdict card (`web/swing3d.js`), demo traces
  (`web/demo_traces.json`), SW cache v8, tests.html 17/17. `bb74fa9`.
- [x] 3D-5 Docs (03 §5.2, 09 step F, STATUS, firmware README); pytest 107 passed. `80029c9`.
  Bin sent: `firmware/dist/golfsense_sticks3_v0.4.0_80029c9.zip` (merged sha256 a0955be6…,
  1,024,720 B; sticks3 958.8 kB / 57.7 kB RAM); ELF kept as `dist/…_80029c9.elf` (git-ignored).

## Reset after each swing (2026-12-03): fix in the 80029c9 bin, waiting on the user's test
* Cause (most likely; no log yet): the onset fits called `std::pow` on doubles ~10^6 times per
  swing; no double FPU, so one analysis could pass the 5 s task watchdog while the analysis task
  (core 0, prio 3) starved idle0 → panic reset.
* Fix `39f8089`: `ipow()` by multiplication (shared: also speeds `p3`, results unchanged; compares
  ALL MATCH); StickS3 analysis task at idle priority; reset reason at boot (`reset reason: …`) and
  in hello (`"rst"`).
* If it still resets: ask for the serial log around the reset (panic text + `Backtrace:`), decode
  with `xtensa-esp32s3-elf-addr2line -pfiaC -e dist/golfsense_sticks3_v0.4.0_80029c9.elf`.
  Check the `analysis N ms` line: SR-6 wants ≤ 200 ms; most maths is still double (a float pass
  may be needed).

## Waiting on the user
1. **Flash and test the 80029c9 bin** (reset fix + 3D trace; offset 0x0; sha256 a0955be6…), sent
   2026-12-03. App: reload to get SW cache v8. Asked for: does it still reset (hello `rst`); the
   `analysis … ms` and `trace: … points` serial lines; does "Swing in 3D" look right; and still:
   * the serial lines per motion (`window <class>, end <reason>, analysis … ms …`, `no swing: …`);
   * labelled manual recordings (Setup → "Record 5 s", then "Raw data of last motion"), e.g. a full
     swing, a half swing, a waggle, a putt;
   * HW-1: confirm the IMU axes (X along the stick toward the USB end) — the new default mount
     assumes it.
   Next on our side when traces arrive: step 0 / tuning of the `lc-0.1` thresholds with
   `sim/raw_report.py swing <csv>` (shows the lifecycle class next to the device's).
2. **BLE connection often fails** (first hardware feedback). Asked for the app's Setup-log error on
   a failed connect. Offered: connect retry + auto-reconnect in the app. No go-ahead yet.
3. **Koei KFBS22B-70-U-BK-SB clamp:** need the listing's bore, rubber, weight and thread. Usable on
   a shaft only if the bore fits ~14–16 mm, the liner is thin and firm, and the total stays
   within ~35 g; for Part 3 only as a slip test fixture (HW-P9).
4. **Print** the cradle fit test, then the cradle (`docs/07_sticks3_cradle.md`), or the user's own
   G3.2 mount (needs a liner for the 15/16 mm bore, docs/09 §3).
5. **StickC Plus2:** not drop-in (ESP32, MPU6886 ~1 kHz, 2 MB PSRAM, no PMIC). Offered a
   simulator study and/or a `stickc_plus2` build. No go-ahead.

## Open questions for the user
* Conflicts 2–6 (doc 06 §4, docs/09 §4; 6 = personal baseline). Nothing changed for them.
* `p3` adoption of the raw-export fields (`k0`, gaps, mount, last reject): StickS3-only for now.
* Firmware version bump: still 0.4.0, shared with `p3` (a bump changes `p3`'s `hello`).
* Resume the Part 3 lighter-clamp study (paused for the brief)?
* Adding the G3.2 brief / STLs to the repo: not decided; don't add them.
* The shared `ipow` fix also changes `p3`'s code (faster, results unchanged): told the user.

## Notes for the next session
* **`pytest sim/tests` rewrites Part 3 files** (`test_kicad`: new UUIDs in `hw/kicad/golfsense.kicad_*`
  and, without KiCad, a re-rendered `golfsense_preview.png`). Restore them before committing
  (`git checkout -- golf-swing-analyzer/hw/kicad/`).
* **`p3` unchanged check:** build `-e p3` in a worktree of `3249281` and now, compare
  `xtensa-esp32s3-elf-size -A` sections (after A–D: `.flash.text` +1.1 kB, rodata +156 B,
  `.dram0.data` +112 B, all from the shared screen code / View; behaviour unchanged).
* Python venv: `/home/user/venvs/golfsim/bin/python`. Cloud environment "golf-swing-analyzer"
  allows the PlatformIO registry and M5Stack's doc hosts; its setup script is unproven until a
  fresh session starts on it.
* Merged image: `esptool merge_bin`, offsets 0x0 / 0x8000 / 0xe000 / 0x10000.
* Checks at the end of step F: pytest 107 passed; compare_lifecycle (double, float, with traces) and
  compare_cpp ALL MATCH; tests.html 17/17. At the end of A–D: pytest 95 passed; `compare_lifecycle.py` (double, float) and
  `compare_cpp.py --float --capture` ALL MATCH; `web/dev/device.html` 7/7 (35 scenarios);
  `web/dev/tests.html` 15/15.

## Resolved
* **StickS3 mount (2026-12-02):** cradle drawn (doc 07, `sim/sticks3_cradle.py`).
* **StickS3 nominal mount (C-5), 2026-12-03:** the StickS3 build now defaults to IMU X along the
  shaft toward the grip (step A′); HW-1 still to confirm.
* **Cloud GitHub access (2026-11-30):** the Claude GitHub app has write access; pushes to `main` work.

## Last commit
`80029c9` (docs step F), `bb74fa9` (app), `850d662` (firmware); see `git log -1` for the WORKLOG commit after it.
