"""Tests of sim/bench_capture.py with a fake serial port (SYNTHETIC data, no device)."""
import numpy as np

import bench_capture as bc
import raw_report as rr


class FakeSerial:
    """Answers `bench ...` like the firmware: a few log lines, the dump (CRLF), more log lines."""

    def __init__(self, dump: str):
        self.dump = dump
        self.out = b""
        self.sent = []

    def reset_input_buffer(self):
        self.out = b""

    def write(self, b):
        self.sent.append(b.decode())
        if b.startswith(b"bench"):
            text = "bench: 400 Hz for 2.0 s; swing capture paused\n" + self.dump + "bench: done; swing capture resumes\n"
            self.out += text.replace("\n", "\r\n").encode()
        elif b.startswith(b"regs"):
            self.out += b"regs 00=24 02=00 21=01 40=ac (ok, INTERNAL_STATUS 1, 1600 Hz)\r\n"

    def read(self, n):
        n = min(n, 777)                       # odd chunk sizes split lines
        chunk, self.out = self.out[:n], self.out[n:]
        return chunk


def _dump():
    rng = np.random.default_rng(1)
    n = 800
    k = np.arange(n)
    raw = np.column_stack([rng.normal(0, 8, (n, 3)), np.tile([0, 0, 2048], (n, 1))]).round().astype(int)
    t = 1_000_000 + np.arange(500) * 4000
    ke = np.minimum((np.arange(500) * 1.6).astype(int), n)
    polls = np.column_stack([t, ke * 0 + 26, np.diff(np.concatenate([[0], ke])), ke, ke * 0])
    hdr = dict(v=1, hz_req=400, seconds=2.0, lsb_g=16.384, lsb_a=2048.0, range_dps=2000, range_g=16,
               cfg_ok=True, set_ok=True, init_status=1, regs="00=24", odr_meas=400.0, skipped=0,
               i2c_fail=0, junk=0, full=False)
    return rr.write_bench_dump(hdr, polls, k, raw)


def test_bench_capture_writes_log_and_checks_crc(tmp_path, capsys):
    ser = FakeSerial(_dump())
    out = tmp_path / "b.log"
    assert bc.main(["bench", "400", "2", "--out", str(out)], ser=ser) == 0
    assert ser.sent == ["bench 400 2\n"]
    text = out.read_text()
    assert "\r" not in text and text.count("\nbench_end ") == 1
    (run,) = rr.parse_bench_dumps(text)
    assert run.crc_ok and len(run.k) == 800
    assert "CRC: ok" in capsys.readouterr().out


def test_corrupted_dump_fails(tmp_path):
    ser = FakeSerial(_dump().replace("s,5,", "s,5,9", 1))
    assert bc.main(["bench", "400", "2", "--out", str(tmp_path / "b.log")], ser=ser) == 1


def test_regs(tmp_path):
    ser = FakeSerial("")
    assert bc.main(["regs", "--out", str(tmp_path / "r.log")], ser=ser) == 0
    assert (tmp_path / "r.log").read_text().startswith("regs 00=24")
