#!/usr/bin/env python3
"""Review part 3b: tolerance sweeps with the rxsim harness (build.sh first).

Each experiment scans one parameter (a clock offset in ppm or a jitter
amplitude in ns) upward from zero on a fixed grid, with fixed seeds, and
records the number of failed frames at every grid point. The boundary
reported is (last value with no failed frame below the first failure,
first value with a failed frame).

Usage (from the repository root):
  python3 review/p3/b_clock_recovery/sweep.py --out OUT --variant frozen eth_offset
  python3 review/p3/b_clock_recovery/sweep.py --out OUT --variant frozen --list
OUT is build.sh's directory; tables go to review/p3/b_clock_recovery/results/.
"""
import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def frange(lo, hi, step):
    n = int(round((hi - lo) / step))
    return [round(lo + i * step, 6) for i in range(n + 1)]


ETH64 = ["--mode", "eth", "--len", "64"]
ETH1518 = ["--mode", "eth", "--len", "1518"]
USB_DATA = ["--mode", "usb", "--kind", "data", "--len", "8"]
USB_ONES = USB_DATA + ["--ones"]
USB_TOKEN = ["--mode", "usb", "--kind", "token"]
USB_HS = ["--mode", "usb", "--kind", "hs"]

# name -> list of (label, base args, frames, swept option, sign, grid)
EXPS = {}


def exp(name, rows):
    EXPS[name] = rows


PPM_ETH = frange(0, 400000, 5000)
PPM_USB = frange(0, 100000, 1000)
NS_ETH = frange(0, 30, 0.5)
NS_USB = frange(0, 400, 10)

exp("eth_offset", [
    (f"{lab} {sg}ppm", base, n, "--ppm", s, PPM_ETH)
    for lab, base, n in (("eth64", ETH64, 2000), ("eth1518", ETH1518, 100))
    for sg, s in (("+", 1), ("-", -1))
])
# jitter at zero offset and at +-200 ppm (transmitter 100 ppm, FACTS E1, plus
# the same again for the chip's own clock)
exp("eth_jitter", [
    (f"{lab} {opt[2:]}{'-' if s < 0 else ''} @{ppm:+d}ppm", base + ["--ppm", str(ppm)], n, opt, s, NS_ETH)
    for lab, base, n in (("eth64", ETH64, 1000), ("eth1518", ETH1518, 60))
    for ppm in (0, 200, -200)
    for opt, s in (("--uni", 1), ("--bin", 1), ("--gauss", 1), ("--dcd", 1), ("--dcd", -1))
])
exp("usb_offset", [
    (f"{lab} {sg}ppm", base, 2000, "--ppm", s, PPM_USB)
    for lab, base in (("data8 random", USB_DATA), ("data8 all-ones", USB_ONES),
                      ("token", USB_TOKEN), ("handshake", USB_HS))
    for sg, s in (("+", 1), ("-", -1))
])
# jitter at zero offset and at +-15200 ppm (1.5 %, FACTS U1, plus 200 ppm for the chip)
exp("usb_jitter", [
    (f"{lab} {opt[2:]} @{ppm:+d}ppm", base + ["--ppm", str(ppm)], 1000, opt, 1, NS_USB)
    for lab, base in (("data8 all-ones", USB_ONES), ("token", USB_TOKEN))
    for ppm in (0, 15200, -15200)
    for opt in ("--alt", "--pair", "--uni", "--bin")
])


def run(binary, args):
    out = subprocess.run([binary] + args, check=True, capture_output=True, text=True).stdout
    kv = dict(x.split("=") for x in out.split()[:2])
    return int(kv["fail"]), int(kv["frames"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.environ.get("OUT", os.path.join(os.environ.get("TMPDIR", "/tmp"), "keyer_p3b")))
    ap.add_argument("--variant", default="frozen")
    ap.add_argument("--seed", default="20261223")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--extra", default="", help="extra rxsim arguments for every run (e.g. '--T 5')")
    ap.add_argument("--tag", default="", help="suffix of the result file")
    ap.add_argument("exps", nargs="*")
    a = ap.parse_args()
    if a.list:
        for k, rows in EXPS.items():
            print(k, len(rows), "rows")
        return
    binary = os.path.join(a.out, "rxsim_" + a.variant)
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    for name in a.exps:
        path = os.path.join(HERE, "results", f"{a.variant}_{name}{a.tag}.tsv")
        with open(path, "w") as fo:
            fo.write("# rxsim_%s, seed %s%s; columns: row, option, last value with no failure, first value with a failure, frames per point, failures at each grid point (value:count)\n"
                     % (a.variant, a.seed, (", extra " + a.extra) if a.extra else ""))
            for label, base, frames, opt, sign, grid in EXPS[name]:
                counts = []
                first_fail = None
                for v in grid:
                    args = base + ["--frames", str(frames), "--seed", a.seed, opt, str(sign * v)] + a.extra.split()
                    f, n = run(binary, args)
                    counts.append((sign * v, f))
                    if f and first_fail is None:
                        first_fail = v
                    # stop three grid points after the first failure
                    if first_fail is not None and len([c for c in counts if abs(c[0]) > first_fail]) >= 3:
                        break
                if first_fail is None:
                    last_ok, ff = sign * grid[-1], "none"
                else:
                    last_ok = sign * grid[grid.index(first_fail) - 1] if grid.index(first_fail) else "none"
                    ff = sign * first_fail
                nonmono = any(f == 0 and first_fail is not None and abs(v) > first_fail for v, f in counts)
                tail = " ".join(f"{v:g}:{f}" for v, f in counts if f or (first_fail is not None and abs(v) >= first_fail))
                line = f"{label}\t{opt}\t{last_ok}\t{ff}\t{frames}\t{tail}{'  NONMONOTONIC' if nonmono else ''}"
                fo.write(line + "\n")
                fo.flush()
                print(line)
                sys.stdout.flush()
        print("wrote", os.path.relpath(path))


if __name__ == "__main__":
    main()
