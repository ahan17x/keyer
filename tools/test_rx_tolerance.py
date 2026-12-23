"""Clock offset and jitter tolerance of the serializer's receivers, on the
chip's own RTL (src/, frozen): every boundary the design review measured.

Source: the design review, docs/REVIEW.md part 3b on branch `review`
(harness review/p3/b_clock_recovery/, tables results/frozen_*.tsv, seed
20261223). The harness is in test/rx_tolerance/ (rxsim.cpp: a transmitter
with its own bit clock, a random start phase per frame and displaced edges,
sampled once a chip cycle into the pads of rx_dut.v = keyer_pins +
keyer_ser, or keyer_s0_pins + keyer_s0_ser for tiles 1 and 2). A frame
passes when the bytes a SERRX loop reads equal the bytes sent, there is one
frame end, the CRC verdict is good and no error flag is set.

Each row below is one boundary of the review's tables: at the last value
with no failed frame every frame must pass; at the first value with a failed
frame at least one must fail. Only those two points run, with the review's
frame counts, so the file takes seconds. docs/RX_TOLERANCE.md has the
figures and what they are compared with.

Needs Verilator 5 (skipped with the reason when absent; a failure instead
when KEYER_RXTOL_REQUIRE is set, as the workflow sets it); the Icarus
cross-check also needs iverilog. The workflow .github/workflows/rx_tolerance.yaml
runs this file.
"""
import concurrent.futures
import os
import shutil
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RXDIR = os.path.join(ROOT, "test", "rx_tolerance")
SEED = "20261223"

ETH64 = "--mode eth --len 64"
ETH1518 = "--mode eth --len 1518"
USB_DATA = "--mode usb --kind data --len 8"
USB_ONES = USB_DATA + " --ones"
USB_TOKEN = "--mode usb --kind token"
USB_HS = "--mode usb --kind hs"

# (receiver build, row, rxsim arguments, swept option, last value with no
#  failed frame, first value with a failed frame, frames per point)
# Values from the review's results/frozen_*.tsv, unchanged.
ROWS = []


def _rows(build, table):
    for r in table:
        ROWS.append((build,) + r)


# 10BASE-T (Manchester, tile 0, T = 3 cycles a half bit at 60 MHz), offset
_rows("frozen", [
    ("eth64 +ppm", ETH64, "--ppm", 200000, 205000, 2000),
    ("eth64 -ppm", ETH64, "--ppm", -250000, -255000, 2000),
    ("eth1518 +ppm", ETH1518, "--ppm", 200000, 205000, 100),
    ("eth1518 -ppm", ETH1518, "--ppm", -250000, -255000, 100),
])
# 10BASE-T jitter at 0 and +-200 ppm: uniform in +-A (uni), +A or -A at
# random (bin), Gaussian sigma (gauss), duty-cycle distortion of either sign (dcd)
_ETH_JIT = {
    # (length, ppm): {option: (last pass, first fail)}
    ("64", 0): {"uni": (8.5, 9.0), "bin": (8.0, 8.5), "gauss": (2.5, 3.0), "dcd": (16.5, 17.0)},
    ("64", 200): {"uni": (8.5, 9.0), "bin": (8.0, 8.5), "gauss": (2.0, 2.5), "dcd": (16.5, 17.0)},
    ("64", -200): {"uni": (8.0, 8.5), "bin": (8.0, 8.5), "gauss": (2.5, 3.0), "dcd": (16.5, 17.0)},
    ("1518", 0): {"uni": (8.5, 9.0), "bin": (8.0, 8.5), "gauss": (3.0, 3.5), "dcd": (16.5, 17.0)},
    ("1518", 200): {"uni": (8.0, 8.5), "bin": (8.0, 8.5), "gauss": (2.5, 3.0), "dcd": (16.5, 17.0)},
    ("1518", -200): {"uni": (8.0, 8.5), "bin": (8.0, 8.5), "gauss": (2.5, 3.0), "dcd": (16.5, 17.0)},
}
for (_len, _ppm), _d in _ETH_JIT.items():
    _base = "--mode eth --len %s --ppm %d" % (_len, _ppm)
    _n = 1000 if _len == "64" else 60
    for _opt, (_ok, _ff) in _d.items():
        _rows("frozen", [("eth%s %s @%+dppm" % (_len, _opt, _ppm), _base, "--" + _opt, _ok, _ff, _n)])
        if _opt == "dcd":
            _rows("frozen", [("eth%s dcd- @%+dppm" % (_len, _ppm), _base, "--dcd", -_ok, -_ff, _n)])

# Low-speed USB (NRZI, T = 40 cycles a bit). Tile 0's keyer_ser, and the same
# rows on tiles 1 and 2's keyer_s0_ser, which the review found to be the same
# receiver.
_USB_OFFSET = [
    ("data8 random +ppm", USB_DATA, "--ppm", 68000, 69000, 2000),
    ("data8 random -ppm", USB_DATA, "--ppm", -69000, -70000, 2000),
    ("data8 all-ones +ppm", USB_ONES, "--ppm", 68000, 69000, 2000),
    ("data8 all-ones -ppm", USB_ONES, "--ppm", -69000, -70000, 2000),
    ("token +ppm", USB_TOKEN, "--ppm", 68000, 69000, 2000),
    ("token -ppm", USB_TOKEN, "--ppm", -69000, -70000, 2000),
    ("handshake +ppm", USB_HS, "--ppm", 98000, 99000, 2000),
    ("handshake -ppm", USB_HS, "--ppm", -95000, -96000, 2000),
]
# jitter at 0 and +-15,200 ppm: edges alternately +A, -A (alt), in pairs
# (pair), uniform in +-A (uni), +A or -A at random (bin)
_USB_JIT = {
    # (packet, ppm): {option: (last pass, first fail)}
    ("data8 all-ones", 0): {"alt": (150, 160), "pair": (150, 160), "uni": (150, 160), "bin": (150, 160)},
    ("data8 all-ones", 15200): {"alt": (110, 120), "pair": (110, 120), "uni": (110, 120), "bin": (110, 120)},
    ("data8 all-ones", -15200): {"alt": (130, 140), "pair": (130, 140), "uni": (140, 150), "bin": (130, 140)},
    ("token", 0): {"alt": (150, 160), "pair": (150, 160), "uni": (150, 160), "bin": (150, 160)},
    ("token", 15200): {"alt": (110, 120), "pair": (110, 120), "uni": (130, 140), "bin": (110, 120)},
    ("token", -15200): {"alt": (130, 140), "pair": (130, 140), "uni": (150, 160), "bin": (130, 140)},
}
_USB_JITTER = []
for (_pkt, _ppm), _d in _USB_JIT.items():
    _base = (USB_ONES if _pkt == "data8 all-ones" else USB_TOKEN) + " --ppm %d" % _ppm
    for _opt, (_ok, _ff) in _d.items():
        _USB_JITTER.append(("%s %s @%+dppm" % (_pkt, _opt, _ppm), _base, "--" + _opt, _ok, _ff, 1000))
for _b in ("frozen", "s0"):
    _rows(_b, _USB_OFFSET + _USB_JITTER)


def _point_args(row, value):
    build, label, base, opt, ok, ff, frames = row
    return base.split() + ["--frames", str(frames), "--seed", SEED, opt, "%g" % value]


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    if shutil.which("verilator") is None:
        why = ("Verilator 5 is not installed: the receive-tolerance harness "
               "(test/rx_tolerance/) is a Verilator C++ bench")
        if os.environ.get("KEYER_RXTOL_REQUIRE"):
            pytest.fail(why)
        pytest.skip(why)
    out = str(tmp_path_factory.mktemp("rx_tolerance"))
    r = subprocess.run(["sh", os.path.join(RXDIR, "build.sh"), out],
                       capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, "build.sh failed:\n" + r.stdout + r.stderr
    return out


def _run(binary, args):
    r = subprocess.run([binary] + args, capture_output=True, text=True, timeout=600, check=True)
    kv = dict(x.split("=") for x in r.stdout.split()[:2])
    return int(kv["fail"]), int(kv["frames"])


@pytest.fixture(scope="module")
def measured(built):
    """Every boundary point, run in parallel: {(row, value): failed frames}."""
    jobs = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=os.cpu_count() or 2) as ex:
        for row in ROWS:
            binary = os.path.join(built, "rxsim_" + row[0])
            for v in (row[4], row[5]):
                jobs[(row, v)] = ex.submit(_run, binary, _point_args(row, v))
        return {k: f.result() for k, f in jobs.items()}


@pytest.mark.parametrize("row", ROWS, ids=["%s: %s" % (r[0], r[1]) for r in ROWS])
def test_boundary(row, measured):
    build, label, base, opt, ok, ff, frames = row
    f_ok, n_ok = measured[(row, ok)]
    f_ff, n_ff = measured[(row, ff)]
    assert n_ok == frames and n_ff == frames
    print("%s %s %s: %g -> %d of %d failed; %g -> %d of %d failed"
          % (build, label, opt, ok, f_ok, frames, ff, f_ff, frames))
    assert f_ok == 0, "%s %s: %d of %d frames failed at %s %g, the review's last value with none" % (
        build, label, f_ok, frames, opt, ok)
    assert f_ff > 0, "%s %s: no frame failed at %s %g, the review's first value with a failure" % (
        build, label, opt, ff)


# The review's crosscheck.sh, frozen and s0 cases (its candidate sketch is
# not part of this repository): Icarus replays the pad levels rxsim wrote,
# cycle for cycle, into the same rx_dut.v, and must log the same bytes and
# frame ends in the same cycles. (receiver, T, SERCFG byte, rxsim arguments)
CROSS = [
    ("frozen", 3, 26, "--mode eth --len 64 --frames 20 --seed 11"),
    ("frozen", 3, 26, "--mode eth --len 64 --frames 20 --seed 12 --bin 9 --ppm 200"),
    ("frozen", 3, 26, "--mode eth --len 64 --frames 20 --seed 13 --uni 14 --ppm -200"),
    ("frozen", 3, 26, "--mode eth --len 1518 --frames 3 --seed 14 --dcd 12 --ppm 100"),
    ("frozen", 3, 26, "--mode eth --len 64 --frames 20 --seed 19 --ppm 205000"),
    ("frozen", 40, 53, "--mode usb --kind data --len 8 --frames 20 --seed 15 --ppm 15000 --alt 60"),
    ("frozen", 40, 53, "--mode usb --kind data --len 8 --ones --frames 20 --seed 16 --ppm -70000"),
    ("frozen", 40, 53, "--mode usb --kind token --frames 20 --seed 17 --uni 150 --ppm -15000"),
    ("s0", 40, 53, "--mode usb --kind data --len 8 --frames 20 --seed 15 --ppm 15000 --alt 60"),
    ("s0", 40, 53, "--mode usb --kind data --len 8 --ones --frames 20 --seed 16 --ppm -70000"),
    ("s0", 40, 53, "--mode usb --kind hs --frames 20 --seed 18 --bin 100"),
]


@pytest.mark.parametrize("case", CROSS, ids=["%s %s" % (c[0], c[3]) for c in CROSS])
def test_icarus_replay_equals_verilator(case, built, tmp_path):
    if shutil.which("iverilog") is None or shutil.which("vvp") is None:
        why = "Icarus Verilog is not installed: the cross-check replays rxsim's pad levels in Icarus"
        if os.environ.get("KEYER_RXTOL_REQUIRE"):
            pytest.fail(why)
        pytest.skip(why)
    build, T, cfg, args = case
    stim, vl, iv = (str(tmp_path / n) for n in ("x.stim", "vl.log", "iv.log"))
    out = subprocess.run([os.path.join(built, "rxsim_" + build)] + args.split() + ["--dump", stim, "--log", vl],
                         capture_output=True, text=True, timeout=600, check=True).stdout
    with open(stim) as fh:
        ncyc = sum(1 for _ in fh)
    subprocess.run(["vvp", "-n", os.path.join(built, "replay_%s.vvp" % build), "+stim=" + stim, "+log=" + iv,
                    "+n=%d" % ncyc, "+T=%d" % T, "+cfg=%d" % cfg],
                   capture_output=True, text=True, timeout=600, check=True)
    with open(vl) as a, open(iv) as b:
        la, lb = a.read(), b.read()
    assert la, "rxsim logged nothing (%s)" % out.strip()
    assert la == lb, "Icarus and Verilator logs differ for %s %s" % (build, args)
