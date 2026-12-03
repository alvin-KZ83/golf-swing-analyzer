# Work log: the hand-off file (rules in CLAUDE.md)

Updated: 2026-12-03, cloud session. **Current task: 3D view of the swing (docs/09 step F), shown
on the app's Now tab below the tempo card** (the user's request, 2026-12-03: "I want the 3d view
of the swing to be shown below the current swing tempo analysis section. Also, provide me the new
bin first"). The current bin (c4975ea, A–D) was re-sent first. Scope: StickS3 + app (Parts 1–2);
`p3` keeps its behaviour. A–D details: `golf-swing-analyzer/docs/09_g32_review.md` §6, `STATUS.md`.

## Plan 3D view (orientation only: club turning about fixed hands, brief §9.3 tier 2)
Design: after each swing the stick sends `{"t":"trace","id","hz","t0","n","q"}`: club→world
quaternions (world: X = target from the face at address, Z = up, from gravity at address), int16
LE, base64, from the address to the window end, 200 Hz, ≤ 800 points (~6.5 kB). Computed from
the analyser's reconstructed rates and bias (`Analyzer::clubTrace`, run right after `analyze`).
- [ ] 3D-1 Python reference `club_trace()` + tests (vs the simulator's true orientation).
- [ ] 3D-2 C++ twin + `compare_lifecycle.py` check (double, float).
- [ ] 3D-3 Firmware (StickS3): send the trace after each swing record; builds; `p3` unchanged.
- [ ] 3D-4 App: "Swing in 3D" card under the verdict card; head path by phase, club at a
  scrubbed moment, face marker, ground + target line, face-on / down-the-line / top, drag, replay;
  stored with the swing; demo session 8 gets simulated traces; tests.
- [ ] 3D-5 Docs (03 protocol, 04/09), STATUS, README; checks; merged bin for the user.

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
