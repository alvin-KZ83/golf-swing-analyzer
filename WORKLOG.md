# Work log: the hand-off file (rules in CLAUDE.md)

Updated: 2026-12-03, cloud session. **Current task: StickS3 reset after each swing (fix `39f8089` sent, waiting on
the user's test); then the 3D view of the swing (docs/09 step F), on the app's Now tab below the tempo card** (the user's request, 2026-12-03: "I want the 3d view
of the swing to be shown below the current swing tempo analysis section. Also, provide me the new
bin first"). The current bin (c4975ea, A–D) was re-sent first. Scope: StickS3 + app (Parts 1–2);
`p3` keeps its behaviour. A–D details: `golf-swing-analyzer/docs/09_g32_review.md` §6, `STATUS.md`.

## Plan 3D view (orientation only: club turning about fixed hands, brief §9.3 tier 2)
Design: after each swing the stick sends `{"t":"trace","id","hz","t0","n","q"}`: club→world
quaternions (world: X = target from the face at address, Z = up, from gravity at address), int16
LE, base64, from the address to the window end, 200 Hz, ≤ 800 points (~6.5 kB). Computed from
the analyser's reconstructed rates and bias (`Analyzer::clubTrace`, run right after `analyze`).
- [x] 3D-1 Python reference `club_trace()` + `sim/tests/test_club_trace.py` (12; shaft within 2–3° of
  the true club up to scratch speed; long-drive speeds clip the gyro: 8–12°). Commit `0d5fa78`.
- [x] 3D-2 C++ `Analyzer::clubTrace` + `compare_lifecycle.py` trace check: ALL MATCH double and float
  (16 swing windows, ≤ 642 points, float |dq| ≤ 1.5e-5). Commit `b604bcd`.
- [x] 3D-3 Firmware (StickS3): `{"t":"trace","id","t0","dt","n","q"}` after each swing record
  (base64 checked vs Python); sticks3 958.8 kB / 57.7 kB RAM; `p3` unchanged. Commit `850d662`.
- [ ] 3D-4 App: "Swing in 3D" card under the verdict card; head path by phase, club at a
  scrubbed moment, face marker, ground + target line, face-on / down-the-line / top, drag, replay;
  stored with the swing; demo session 8 gets simulated traces; tests.
- [ ] 3D-5 Docs (03 protocol, 04/09), STATUS, README; checks; merged bin for the user.

## Reset after each swing (2026-12-03) — fix sent, waiting on the user's test
* The "corrupt bin" was a false alarm (the user: "the bin is fine"); the image here was verified
  region by region (esptool image_info valid).
* The user then reported: **the stick resets after each swing.** Cause found (most likely; no log
  yet): the onset fits in `swing_core.cpp` called `std::pow` on doubles ~10^6 times per swing
  (281 grid points × ~600 samples × 4) and the ESP32-S3 has no double FPU, so one window's
  analysis could exceed the 5 s task watchdog (`CONFIG_ESP_TASK_WDT_PANIC=1`, idle task CPU0
  checked) while the analysis task (core 0, priority 3) starved the idle task → reset. The swing
  path had never run on hardware before (the 6b278f8 image found no swings).
  Stack checked from the ELF: deepest swing path ~8 kB of 16 kB (not the cause).
* Fix `39f8089`: `ipow()` by multiplication (shared code; also speeds `p3`; compare_cpp and
  compare_lifecycle ALL MATCH double + float); StickS3 analysis task at idle priority (can't
  starve idle0; BLE host still above it); reset reason printed at boot (`reset reason: …`) and in
  hello (`"rst"`). Builds: sticks3 954.5 kB / 42.6 kB RAM, p3 764.6 kB.
* Sent `firmware/dist/golfsense_sticks3_v0.4.0_39f8089.zip` (merged sha256 51e6b954…, + parts);
  ELF kept as `dist/golfsense_sticks3_v0.4.0_39f8089.elf` (git-ignored) to decode a backtrace.
* Next when the user reports back: if it still resets, ask for the serial log around the reset
  (panic text + `Backtrace:` line) and decode with `xtensa-esp32s3-elf-addr2line -pfiaC -e <elf>`.
  Also look at the `analysis N ms` line: SR-6 wants ≤ 200 ms; the analysis still does most of its
  maths in double (soft-float) — a float pass may be needed.
* Then resume the 3D work: the WIP commit `8a03ae2` is on `claude/determined-lamport-lf4055`
  (based on `68a2caa`); bring it onto main (it touches swing_core.cpp too: merge, re-run both
  compares), then 3D-3..3D-5.

## Waiting on the user
1. **Flash and test A–D on the stick.** Merged image `firmware/dist/golfsense_sticks3_v0.4.0_c4975ea_merged.bin`
   (git-ignored; offset 0x0; sha256 5cbe16156a030a58…), sent 2026-12-03. App: reload to get SW cache v7.
   Asked for:
   * the serial lines per motion (`window <class>, end <reason>, analysis … ms …`, `no swing: …`);
   * labelled manual recordings (Setup → "Record 5 s", then "Raw data of last motion"), e.g. a full
     swing, a half swing, a waggle, a putt;
   * HW-1: confirm the IMU axes (X along the stick toward the USB end) — the new default mount
     assumes it.
   Next on our side when traces arrive: step 0 / tuning of the `lc-0.1` thresholds with
   `sim/raw_report.py swing <csv>` (shows the lifecycle class next to the device's).
2. **BLE connection often fails** (first hardware feedback). Asked for the app's Setup-log error on
   a failed connect. Offered: connect retry + auto-reconnect in the app. No go-ahead yet.
3. **3D view of the swing** (docs/09 step F): orientation-only (club turning about a fixed pivot),
   first a PC plot in `raw_report.py swing`, then the app. No go-ahead yet.
4. **Koei KFBS22B-70-U-BK-SB clamp:** need the listing's bore, rubber, weight and thread. Usable on
   a shaft only if the bore fits ~14–16 mm, the liner is thin and firm, and the total stays
   within ~35 g; for Part 3 only as a slip test fixture (HW-P9).
5. **Print** the cradle fit test, then the cradle (`docs/07_sticks3_cradle.md`), or the user's own
   G3.2 mount (needs a liner for the 15/16 mm bore, docs/09 §3).
6. **StickC Plus2:** not drop-in (ESP32, MPU6886 ~1 kHz, 2 MB PSRAM, no PMIC). Offered a
   simulator study and/or a `stickc_plus2` build. No go-ahead.

## Open questions for the user
* Conflicts 2–6 (doc 06 §4, docs/09 §4; 6 = personal baseline). Nothing changed for them.
* `p3` adoption of the raw-export fields (`k0`, gaps, mount, last reject): StickS3-only for now.
* Firmware version bump: still 0.4.0, shared with `p3` (a bump changes `p3`'s `hello`).
* Resume the Part 3 lighter-clamp study (paused for the brief)?
* Adding the G3.2 brief / STLs to the repo: not decided; don't add them.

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
* Checks at the end of A–D: pytest 95 passed; `compare_lifecycle.py` (double, float) and
  `compare_cpp.py --float --capture` ALL MATCH; `web/dev/device.html` 7/7 (35 scenarios);
  `web/dev/tests.html` 15/15.

## Resolved
* **StickS3 mount (2026-12-02):** cradle drawn (doc 07, `sim/sticks3_cradle.py`).
* **StickS3 nominal mount (C-5), 2026-12-03:** the StickS3 build now defaults to IMU X along the
  shaft toward the grip (step A′); HW-1 still to confirm.
* **Cloud GitHub access (2026-11-30):** the Claude GitHub app has write access; pushes to `main` work.

## Last commit
`b4364b4` (docs A–D), `1bedb02` (app), `c4975ea` (firmware); see `git log -1` for the WORKLOG commit after it.
