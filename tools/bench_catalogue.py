"""One catalogue protocol on the FPGA board, recorded by the AD3 and judged
by the protocol's own judge (docs/BENCH.md section 7, docs/FACTORY.md).

    python3 tools/bench_catalogue.py ID --serial PORT [--clock 50e6] [--core K]
                                    [--seconds S] [--rate HZ] [--lead S]
    python3 tools/bench_catalogue.py ID --csv captures/wf/cat_ID.csv [--clock 50e6]

ID is the judge's id: tools/judges/test_judge_ID.py. That judge's
`rtl_case(clk_hz)` gives the firmware, its symbols, the bytes for thread 0's
inbox, the pins and `check(rig)`. The nightly RTL run uses the same
case.

Steps on the board:
1. Assemble the firmware at the board's clock (`--clock`, 50 MHz on the
   Tang Primer 25K).
2. Stop the core, load the program, and push the inbox bytes. On a Keyer-N
   chip `--core K` is used, and OWN gives every pin to tile K.
3. Start `tools/wf_capture.sh cat_ID SECONDS RATE` with the catalogue's
   workspace (`tools/wf/keyer_catalogue.dwf3work`, DIO 0 to 15), wait
   `--lead` seconds for it to start recording, then run thread 0. With
   `--buffered`, `tools/wf_capture_buf.sh` instead: the AD3's buffer with
   the rate and trigger saved in `tools/wf/keyer_catalogue_fast.dwf3work`
   (BENCH 8.6), and thread 0 starts once the capture is armed.
4. When the capture is exported, judge it.

With `--csv FILE`, the board and the capture are skipped and FILE is
judged. The tests use this, and so does a recording made by hand.

Judging: the AD3's DIO lines are mapped back to Keyer pins through the
catalogue's bench set (F-007 in docs/FACTORY_LOG.md, `BENCH_DIO` below).
A `CaptureRig` offers the recording through the part of the judge's Rig
interface that a check reads: `edges(pin)`, `vcd(path, pins)`, `ns`,
`cycles` and `clk_hz`, with times in cycles of the board's clock.
`check(rig)` then runs as it does on the RTL. It sends the recording to
sigrok's decoder and compares the result with the message.

A case whose `models` list is not empty needs the judge's Python model of
the other side on the wire. The bench cannot run that model, so such a
case stops with a message rather than judging a half-run protocol.

SPDX-License-Identifier: Apache-2.0
"""

import math
import argparse
import importlib.util
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ad3_capture  # noqa: E402
import proto_judge as pj  # noqa: E402

# F-007: Keyer pin -> AD3 DIO. Outputs uo5 to uo7 (pins 21 to 23) on DIO 6
# to 8, uio4 to uio7 (pins 4 to 7) on DIO 9 to 12, inputs ui3 to ui5 (pins
# 11 to 13) on DIO 13 to 15.
BENCH_DIO = {21: 6, 22: 7, 23: 8, 4: 9, 5: 10, 6: 11, 7: 12, 11: 13, 12: 14, 13: 15}
BENCH_CLOCK = 50_000_000
WORKSPACE = os.path.join(ROOT, "tools", "wf", "keyer_catalogue.dwf3work")
FAST_WORKSPACE = os.path.join(ROOT, "tools", "wf", "keyer_catalogue_fast.dwf3work")   # BENCH 8.6


class BenchError(Exception):
    pass


def load_judge(pid):
    path = os.path.join(HERE, "judges", "test_judge_%s.py" % pid.replace("-", "_"))
    if not os.path.exists(path):
        raise BenchError("no judge %s" % path)
    spec = importlib.util.spec_from_file_location("bench_judge_%s" % pid.replace("-", "_"), path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not hasattr(mod, "rtl_case"):
        raise BenchError("%s has no rtl_case()" % path)
    return mod


def get_case(mod, clk_hz):
    """rtl_case(clk_hz) where the judge takes a clock, else rtl_case()."""
    try:
        return mod.rtl_case(clk_hz)
    except TypeError:
        return mod.rtl_case()


class CaptureRig:
    """A recording from the AD3, offered through the part of
    proto_judge.Rig's interface that a judge's check reads. Times are in
    cycles of `clk_hz` from the first sample."""

    def __init__(self, sigs, t_end_ns, clk_hz, dio=BENCH_DIO, rate_hz=None):
        self.clk_hz = clk_hz
        self.t_end_ns = t_end_ns
        self.half = None
        raw = {}
        for pin, ch in dio.items():
            try:
                raw[pin] = ad3_capture.signal(sigs, str(ch))
            except ad3_capture.Ad3Error:
                continue
        if rate_hz and abs(rate_hz / float(clk_hz) - 2.0) < 1e-6:
            self.half = self._reading(raw)
        self._edges = {pin: [(self.cycles(t), v) for t, v in e] for pin, e in raw.items()}
        self.cycle = self.cycles(t_end_ns)

    def _reading(self, raw):
        """Two samples a clock cycle (FB-046): a sampled edge time is a
        whole or a half cycle, and which cycle a half belongs to is one of
        two readings for the whole recording (the sampler's phase against
        the chip's clock). `round` took exact halves to the even cycle, so
        a steady 5-cycle clock read 6, 4, 6, 4. Each reading is tried and
        the one with the fewest different edge-to-edge intervals is kept:
        the sampler's phase is one value, not one that alternates."""
        best = None
        for c in (0.25, 0.75):
            kinds = 0
            for e in raw.values():
                k = [math.floor(t * self.clk_hz / 1e9 - c + 0.5) for t, _ in e[1:]]
                kinds += len(set(b - a for a, b in zip(k, k[1:])))       # edge to the next edge
                kinds += len(set(b - a for a, b in zip(k, k[2:])))       # and to the next the same way
            if best is None or kinds < best[0]:
                best = (kinds, c)
        return best[1]

    def ns(self, cycles):
        return cycles * 1e9 / self.clk_hz

    def cycles(self, ns):
        if self.half is not None:
            # the first sample (time 0) stays cycle 0 under either reading
            return int(math.floor(ns * self.clk_hz / 1e9 - self.half + 0.5) - math.floor(0.5 - self.half))
        return int(round(ns * self.clk_hz / 1e9))

    def edges(self, pin, trace=None):
        if trace is not None:
            raise BenchError("a recording has no other trace")
        if pin not in self._edges:
            raise BenchError("pin %d is not in the recording (pins recorded: %s)" % (pin, sorted(self._edges)))
        out = []
        for c, v in self._edges[pin]:
            if not out or out[-1][1] != v:
                out.append((c, v))
        return out

    def level(self, pin):
        return self.edges(pin)[-1][1]

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, t_end if t_end is not None else self.cycle, res_ns)


def n_tiles_ok(mark, args):
    return mark[0] != args.core and 18 <= mark[1] <= 23


def from_mark(t_end, sigs, ch):
    """Time 0 at the reset mark: the first rise of DIO `ch` (FB-051). What
    is before it is dropped; every line keeps the level it had there."""
    rises = [t for t, v in ad3_capture.signal(sigs, str(ch))[1:] if v == 1]
    if not rises:
        raise BenchError("no reset mark on DIO %d: the recording does not show the chip's start" % ch)
    t0 = rises[0]
    out = {}
    for name, e in sigs.items():
        lvl = e[0][1]
        for t, v in e:
            if t <= t0:
                lvl = v
        out[name] = [(0, lvl)] + [(t - t0, v) for t, v in e if t > t0]
    return t_end - t0, out


def settled(sigs, names, min_ns):
    """The lines `names` as one bus: edges that follow one another by less
    than `min_ns` are one change of the bus, placed at its last edge. A
    line that goes and comes back within one change does not change."""
    ev = sorted((t, n, v) for n in names for t, v in sigs[n][1:])
    groups = []
    for t, n, v in ev:
        if groups and t - groups[-1][-1][0] < min_ns:
            groups[-1].append((t, n, v))
        else:
            groups.append([(t, n, v)])
    out = dict(sigs)
    for n in names:
        out[n] = [sigs[n][0]]
    for g in groups:
        t_last = g[-1][0]
        final = {}
        for t, n, v in g:
            final[n] = v
        for n, v in final.items():
            if out[n][-1][1] != v:
                out[n].append((t_last, v))
    return out


def judge_csv(case, path, clk_hz, dio=BENCH_DIO, rate_hz=None, mark_dio=None, settle_ns=None):
    """Run the case's check on a recording; raises AssertionError on a fail.
    `rate_hz`: the recording's sample rate, when it is known. `mark_dio`:
    the DIO of the reset mark, when the recording has one. `settle_ns`: for
    a row the survey lists with pulses shorter than its mode resolves, the
    case's lines are read as one bus that takes this long to change."""
    t_end, sigs = ad3_capture.read_capture(path)
    if settle_ns:
        names = []
        for p_ in case["pins"].values():
            for name in sigs:
                if p_ in dio and name.replace(" ", "").lower() == "dio%d" % dio[p_]:
                    names.append(name)
        sigs = settled(sigs, names, settle_ns)
    if mark_dio is not None:
        t_end, sigs = from_mark(t_end, sigs, mark_dio)
    rig = CaptureRig(sigs, t_end, clk_hz, dio, rate_hz)
    missing = [n for n, p in case["pins"].items() if p not in dio]
    if missing:
        raise BenchError("pins %s are outside the bench set (F-007)" % missing)
    case["check"](rig)
    return rig


def run_board(case, args, name):
    import keyerasm
    import keyerhost as kh

    if case["models"]:
        raise BenchError("this case needs the judge's model of the other side on the wire; "
                         "the bench has no such stimulus yet (BENCH.md 7)")
    if len(case["inbox"]) > 16:
        raise BenchError("the inbox holds 16 bytes; the case has %d" % len(case["inbox"]))
    fw = pj.fw_path(case["fw"])
    sym = dict(case.get("symbols") or {})
    sym["CLK_HZ"] = int(args.clock)
    with open(fw) as f:
        words, _, _ = keyerasm.assemble(f.read(), symbols=sym)
    image = keyerasm.to_list(words, size=max(words) + 1)
    t = kh.open_serial(args.serial, int(args.clock))
    host = kh.KeyerHost(t)

    mark = getattr(args, "mark", None)       # (tile, pin 18..23): a reset mark for a Record-mode recording
    if mark:
        if not n_tiles_ok(mark, args):
            raise BenchError("the reset mark needs a second tile and a uo pin (got %r)" % (mark,))
        with open(pj.fw_path("reset_mark.s")) as f:
            mw, _, _ = keyerasm.assemble(f.read(), symbols={"CLK_HZ": int(args.clock)})
        mark_image = keyerasm.to_list(mw, size=max(mw) + 1)

    async def prepare():
        await host.reset()
        n, _ = await host.mcid()
        h = host
        if n:
            await host.coresel(1 << args.core)
            await host.own([1 << args.core] * kh.OWN_BYTES)
            h = kh.KeyerHost(t, core=args.core)
        await h.stop()
        await h.load_program(image)
        await h.fifo_clear(0xF)
        await h.push(0, case["inbox"])
        if mark:
            # the reset mark (FB-051): tile `mark[0]` owns the mark's pin and holds fw/reset_mark.s
            own = [1 << args.core] * kh.OWN_BYTES
            own[mark[1] - 10] = 1 << mark[0]
            await host.own(own)
            await host.coresel(1 << mark[0])
            hm = kh.KeyerHost(t, core=mark[0])
            await hm.stop()
            await hm.load_program(mark_image)
            await host.coresel(1 << args.core)
        return h

    h = kh.run_sync(prepare())
    if args.buffered:
        # the buffer of a saved workspace, armed on its trigger: start the
        # firmware once the script says "armed" (tools/wf_capture_buf.sh)
        env = dict(os.environ, KEYER_WF_WORKSPACE=os.environ.get("KEYER_WF_WORKSPACE", FAST_WORKSPACE))
        status = os.path.join(ROOT, "captures", "wf", name + ".status")
        if os.path.exists(status):      # an earlier run's "armed" must not start this one early (FB-048)
            os.remove(status)
        cap = subprocess.Popen(["bash", os.path.join(HERE, "wf_capture_buf.sh"), name, str(args.seconds)],
                               cwd=ROOT, env=env)
        for _ in range(int(args.lead * 10) + 600):
            if os.path.exists(status) and "armed" in open(status).read():
                break
            if cap.poll() is not None:
                break
            time.sleep(0.1)
        time.sleep(0.5)
    else:
        env = dict(os.environ, KEYER_WF_WORKSPACE=os.environ.get("KEYER_WF_WORKSPACE", WORKSPACE))
        cap = subprocess.Popen(["bash", os.path.join(HERE, "wf_capture.sh"), name, str(args.seconds),
                                str(int(args.rate))], cwd=ROOT, env=env)
        time.sleep(args.lead)
    if mark:
        # both tiles' thread 0 in one register write, so the mark is the start
        kh.run_sync(host.batch([("w", kh.R_CORESEL, [(1 << args.core) | (1 << mark[0])]), ("w", kh.R_CTRL, [1]),
                                ("w", kh.R_CORESEL, [1 << args.core])]))
    else:
        kh.run_sync(h.run(1))
    if cap.wait() != 0:
        raise BenchError("the capture failed (captures/wf/%s.status)" % name)
    out = kh.run_sync(h.pop(0))
    t.close()
    return os.path.join(ROOT, "captures", "wf", name + ".csv"), out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("id")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--serial")
    src.add_argument("--csv")
    ap.add_argument("--clock", type=float, default=BENCH_CLOCK)
    ap.add_argument("--core", type=int, default=0)
    ap.add_argument("--seconds", type=float, default=10)
    ap.add_argument("--rate", type=float, default=1_000_000)
    ap.add_argument("--lead", type=float, default=8)
    ap.add_argument("--buffered", action="store_true",
                    help="record into the AD3's buffer with the trigger of tools/wf/keyer_catalogue_fast.dwf3work "
                         "(BENCH 8.6; protocols too fast for Record mode)")
    a = ap.parse_args(argv)
    clk = int(a.clock)
    try:
        case = get_case(load_judge(a.id), clk)
        path, out = (a.csv, None) if a.csv else run_board(case, a, "cat_" + a.id.replace("-", "_"))
        if out:
            print("outbox 0: %s" % " ".join("%02X" % b for b in out))
        judge_csv(case, path, clk)
    except (BenchError, ad3_capture.Ad3Error, pj.SigrokError, OSError) as e:
        print("%s: %s" % (a.id, e))
        return 2
    except AssertionError as e:
        print("%s FAIL on the bench recording %s: %s" % (a.id, path, e))
        return 1
    print("%s PASS: %s decoded by sigrok, as on the RTL" % (a.id, path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
