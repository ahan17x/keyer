"""tools/ad3_capture.py without the device: the stimulus bits, the VCD
writer and reader, the WaveForms CSV reader in both layouts it may take,
and the UART and frequency decoders, on synthetic samples.

SPDX-License-Identifier: Apache-2.0
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ad3_capture as ad3  # noqa: E402

RATE = 500_000


def synth(bits_by_pin, n, rate=RATE):
    """Sample words from {pin: function(t_seconds) -> 0/1}."""
    return [sum(f(i / rate) << p for p, f in bits_by_pin.items()) for i in range(n)]


def uart_wave(data, baud, t0=0.001):
    bits = ad3.uart_bits(data, idle_bits=0)
    return lambda t: 1 if t < t0 or int((t - t0) * baud) >= len(bits) else bits[int((t - t0) * baud)]


def square(hz):
    return lambda t: int((t * hz * 2) % 2 < 1)


def test_uart_bits_and_packing():
    assert ad3.uart_bits([0x90], idle_bits=1) == [1, 0, 0, 0, 0, 0, 1, 0, 0, 1, 1, 1]
    assert ad3.pack_bits([1, 0, 0, 0, 0, 0, 0, 0, 1]) == [0x01, 0x01]
    assert ad3.pack_bits([0, 1, 1]) == [0x06]


def test_vcd_round_trip_and_decoders(tmp_path):
    midi = [0x90, 0x3C, 0x64, 0x80, 0x3C, 0x40]
    s = synth({0: uart_wave(midi, 31250), 1: square(440.0)}, 50_000)
    t_end, edges = ad3.samples_to_edges(s, RATE)
    assert t_end == 100_000_000
    p = tmp_path / "c.vcd"
    ad3.write_vcd(str(p), t_end, edges, {0: "midi"})
    t2, sigs = ad3.read_vcd(str(p))
    assert t2 == t_end and set(sigs) == {"midi", "dio1"} | {"dio%d" % b for b in range(2, 8)}
    got = ad3.uart_decode(ad3.signal(sigs, "midi"), t2, 31250)
    assert [b for _, b, ok in got] == midi and all(ok for _, _, ok in got)
    assert abs(got[0][0] - 1_000_000) <= 2000            # the first start bit at 1 ms, within a sample
    n, mean, lo, hi = ad3.square_stats(ad3.signal(sigs, 1))
    assert n == 42 and abs(mean - 440.0) < 0.5 and lo <= 440.0 <= hi   # rises at k/440 s, k = 1..43


def test_uart_framing_error_and_glitch():
    bits = [1] * 4 + [0] + [1] * 8 + [0] + [1] * 4   # stop bit low
    edges = [(0, 1)]
    for i, b in enumerate(bits):
        if b != edges[-1][1]:
            edges.append((i * 32_000, b))
    got = ad3.uart_decode(edges, len(bits) * 32_000, 31250)
    assert got[0][1] == 0xFF and got[0][2] is False


@pytest.mark.parametrize("layout", ["columns", "bus"])
def test_waveforms_csv_layouts(tmp_path, layout):
    s = synth({0: uart_wave([0xC3], 31250, 0.0002), 3: square(1000.0)}, 2000)
    p = tmp_path / "x.csv"
    with open(p, "w") as f:
        f.write("#Digilent WaveForms Logic Analyzer Acquisition\n#Sample rate: 500000Hz\n\n")
        if layout == "columns":
            f.write("Time (s),DIO 0,DIO 3\n")
            for i, w in enumerate(s):
                f.write("%.7f,%d,%d\n" % (i / RATE - 0.001, w & 1, (w >> 3) & 1))
        else:
            f.write("Time (s),DIO 7:0\n")
            for i, w in enumerate(s):
                f.write("%.7f,%d\n" % (i / RATE, w))
    t_end, sigs = ad3.read_waveforms_csv(str(p))
    assert t_end == 4_000_000
    got = ad3.uart_decode(ad3.signal(sigs, 0), t_end, 31250)
    assert [(b, ok) for _, b, ok in got] == [(0xC3, True)]
    assert abs(got[0][0] - 200_000) <= 2000
    n, mean, _, _ = ad3.square_stats(ad3.signal(sigs, 3))
    assert n == 2 and abs(mean - 1000.0) < 1e-6         # rises at 1, 2, 3 ms


def test_command_line_decode(tmp_path, capsys):
    s = synth({0: uart_wave([0x12], 31250)}, 1000)
    t_end, edges = ad3.samples_to_edges(s, RATE)
    p = tmp_path / "d.vcd"
    ad3.write_vcd(str(p), t_end, edges)
    assert ad3.main(["decode", str(p), "--uart", "0"]) == 0
    assert "12" in capsys.readouterr().out
    assert ad3.main(["decode", str(p), "--uart", "9"]) == 1


@pytest.mark.skipif(not __import__("shutil").which("sigrok-cli") and not os.environ.get("KEYER_REQUIRE_SIGROK"),
                    reason="sigrok-cli not installed")
def test_sigrok_reads_our_vcd(tmp_path):
    """An independent reader: sigrok's VCD input and UART decoder give the
    same bytes from the file write_vcd makes."""
    import subprocess
    midi = [0x90, 0x3C, 0x64]
    s = synth({0: uart_wave(midi, 31250)}, 2000)
    t_end, edges = ad3.samples_to_edges(s, RATE)
    p = tmp_path / "s.vcd"
    ad3.write_vcd(str(p), t_end, edges)
    out = subprocess.run(["sigrok-cli", "-i", str(p), "-P", "uart:rx=dio0:baudrate=31250",
                          "-A", "uart=rx-data"], capture_output=True, text=True, check=True).stdout
    assert [int(line.split()[-1], 16) for line in out.splitlines()] == midi


def test_real_waveforms_header(tmp_path):
    """The header WaveForms 3.24.4 wrote on the bench (2026-12-14): channels
    newest first, named with two spaces."""
    p = tmp_path / "w.csv"
    p.write_text("#Digilent WaveForms Logic Analyzer Acquisition\n#Sample rate: 500000Hz\n\n"
                 "Time (s),DIO  1,DIO  0\n-0.001,0,1\n-0.000998,1,0\n-0.000996,1,0\n")
    t_end, sigs = ad3.read_waveforms_csv(str(p))
    assert ad3.signal(sigs, 0) == [(0, 1), (2000, 0)]
    assert ad3.signal(sigs, "1") == [(0, 0), (2000, 1)]
    assert ad3.signal(sigs, "DIO 1") is sigs["DIO  1"]


def test_a_csv_cut_to_its_changes_reads_the_same(tmp_path):
    """changes_csv: the same edges, the same end and far fewer rows, on the
    AD3's own layout (comment lines, a header with two spaces, times that
    begin negative)."""
    import random
    r = random.Random(84)
    rows, lv, t = [], [1, 1, 0, 0, 0], -0.5
    for i in range(20000):
        if r.random() < 0.01:
            lv[r.randrange(5)] ^= 1
        rows.append("%.6g,%s" % (t + i * 1e-6, ",".join(map(str, lv))))
    full, small = tmp_path / "full.csv", tmp_path / "small.csv"
    full.write_text("#Digilent WaveForms Logic Analyzer Acquisition\n#Sample rate: 1e+06Hz\n\n"
                    "Time (s),DIO  4,DIO  3,DIO  2,DIO  1,DIO  0\n" + "\n".join(rows) + "\n")
    kept = ad3.changes_csv(str(full), str(small))
    assert kept < 600
    assert ad3.read_waveforms_csv(str(small)) == ad3.read_waveforms_csv(str(full))
    # a recording with no change at all keeps its length
    full.write_text("Time (s),DIO  4,DIO  3\n" + "".join("%.6g,1,1\n" % (i * 1e-6) for i in range(500)))
    assert ad3.changes_csv(str(full), str(small)) == 3
    assert ad3.read_waveforms_csv(str(small)) == ad3.read_waveforms_csv(str(full))
