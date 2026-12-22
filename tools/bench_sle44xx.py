"""The sle44xx card on the bench with the reader inside the chip (F-013 3 in
docs/FACTORY_LOG.md, docs/BENCH.md 8.6 item 3).

    python3 tools/bench_sle44xx.py --serial PORT [--clock 50e6] [--seconds S]
                                   [--rate HZ] [--lead S]
    python3 tools/bench_sle44xx.py --csv captures/wf/cat_sle44xx_loop.csv [--clock 50e6]

Keyer plays the SLE 4432/4442 card on tile 0 (fw/sle44xx.s, the catalogue
firmware, unchanged) and the card reader on tile 1 (fw/sle44xx_reader.s).
The judge's `rtl_case` has the reader as a Python line model, which the
bench cannot run (tools/bench_catalogue.py refuses such a case); here the
reader is firmware, so nothing outside the chip drives a line:

  RST  uo6 (pin 22), tile 1's, looped back to ui3 (LOOP byte 0 = 0x86)
  CLK  uo7 (pin 23), tile 1's, looped back to ui4 (LOOP byte 1 = 0x87)
  I/O  uio4 (pin 4), owned by tiles 0 and 1 (OWN byte 4 = 0b011): the
       wired-AND of the card's and the reader's open-drain drive (16.3),
       the pull-up as the high level

Every other output stays with tile 0, which does not drive it (CORESEL,
OWN and LOOP: SEMANTICS 16.2, 18.3). The AD3 records the three pads on
its bench set (F-007: uo6 DIO 7, uo7 DIO 8, uio4 DIO 9; BENCH.md 8.1 W5 to
W7, no new wire), and the judge's own check runs on them: `loop_case`
wraps the recording so that the check's RST (pin 11) and CLK (pin 12)
read uo6 and uo7.

`loop_case(clk_hz)` returns the shape of the judge's `rtl_case` (fw,
clk_hz, symbols, inbox, models, cycles, pins, check: the card's tile, with
`pins` the pads the bench records) plus `tiles` (per tile: firmware and
inbox), `own`, `loop`, `start` (the CORESEL mask started together) and
`outbox` (what each tile's thread 0 must hand back). `load` and `start`
set it up through keyerhost on any transport: the board's serial bridge,
keyersim_n.ModelTransport (tools/test_sle44xx_loop.py) and the cocotb
SimTransport (test/test_sle44xx_loop.py).

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ad3_capture  # noqa: E402
import bench_catalogue as bc  # noqa: E402
import keyerasm  # noqa: E402
import keyerhost as kh  # noqa: E402
import proto_judge as pj  # noqa: E402

CARD, READER = 0, 1                 # tiles
READER_FW = "sle44xx_reader.s"
RST_PAD, CLK_PAD, IO_PAD = 22, 23, 4  # uo6, uo7, uio4
OWN = [0b001] * kh.OWN_BYTES
OWN[4] = 0b011                      # uio4: I/O, card and reader (wired-AND)
OWN[12] = OWN[13] = 0b010           # OWN bytes 12, 13 = pins 22, 23 (uo6, uo7): the reader's
LOOP = [kh.loop_byte(6), kh.loop_byte(7)]   # ui3 <- uo6 (RST), ui4 <- uo7 (CLK)
NAME = "cat_sle44xx_loop"


class Remap:
    """A rig whose pins are read under other numbers: `pins` maps the pin a
    check asks for to the pin recorded (edges and vcd); everything else is
    the wrapped rig's."""

    def __init__(self, rig, pins):
        self.rig, self.map = rig, dict(pins)

    def __getattr__(self, name):
        return getattr(self.rig, name)

    def edges(self, pin, trace=None):
        p = self.map.get(pin, pin)
        return self.rig.edges(p) if trace is None else self.rig.edges(p, trace)

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        return self.rig.vcd(path, {n: self.map.get(p, p) for n, p in pins.items()},
                            edges=edges, res_ns=res_ns, t_end=t_end)


class PadRig:
    """A recording of a Keyer-N chip's 24-bit pad vector (keyersim_n.KeyerN
    .pad(): uio levels, ui, uo[7:2]), offered through the part of
    proto_judge.Rig's interface a check reads. `record(cycle, pad)` once a
    cycle (or on change); cycles count from the first record."""

    edges = pj.Rig.edges
    ns = pj.Rig.ns
    cycles = pj.Rig.cycles

    def __init__(self, clk_hz):
        self.clk_hz = int(clk_hz)
        self.trace = []
        self.t0 = None
        self.cycle = 0

    def record(self, cycle, pad):
        if self.t0 is None:
            self.t0 = cycle
        self.cycle = cycle - self.t0
        if not self.trace or self.trace[-1][1] != pad:
            self.trace.append((self.cycle, pad))

    def level(self, pin):
        return (self.trace[-1][1] >> pin) & 1

    def vcd(self, path, pins, edges=None, res_ns=None, t_end=None):
        sig = {n: (edges or {}).get(n) or self.edges(p) for n, p in pins.items()}
        return pj.write_vcd(path, self.clk_hz, sig, t_end if t_end is not None else self.cycle, res_ns)


def judge():
    return bc.load_judge("sle44xx")


def loop_case(clk_hz=bc.BENCH_CLOCK):
    """The judge's rtl_case(clk_hz) with the reader on tile 1 (module
    docstring). The same plan (one reset with the ATR, one read of the last
    4 bytes of main memory), the same card inbox and the same check, on
    the pads uo6, uo7 and uio4."""
    j = judge()
    base = j.rtl_case(clk_hz)
    p = j.rtl_plan()
    ops = [op for op in p.script if op[0] != "slow"]
    assert [op[0] for op in ops] == ["reset", "cmd"] and ops[0][1] == 32, ops
    _, ctrl, addr, data, nbytes = ops[1]
    payload = list(base["inbox"][4:])
    assert len(payload) == nbytes and 1 <= nbytes <= 11
    check = base["check"]

    def loop_check(rig):
        check(Remap(rig, {j.RST: RST_PAD, j.CLK: CLK_PAD, j.IO: IO_PAD}))

    return dict(fw=base["fw"], clk_hz=clk_hz, symbols={}, inbox=list(base["inbox"]), models=[],
                cycles=base["cycles"] + int(100e-6 * clk_hz),   # the reader's script, with room
                pins={"rst": RST_PAD, "clk": CLK_PAD, "io": IO_PAD}, check=loop_check,
                tiles={CARD: dict(fw=base["fw"], inbox=list(base["inbox"])),
                       READER: dict(fw=READER_FW, inbox=[ctrl, addr, data, nbytes])},
                own=list(OWN), loop=list(LOOP), start=(1 << CARD) | (1 << READER),
                outbox={CARD: [ctrl, addr, data],                    # fw/sle44xx.s: the command
                        READER: list(j.ATR) + payload + [0]})        # ATR, the bytes, status 0


def image(name, clk_hz):
    """A firmware's words at a clock, as many as it uses (at most 256)."""
    words, _, _ = pj.assemble(pj.fw_path(name), clk_hz)
    used = max(i for i, w in enumerate(words) if w) + 1
    return words[:used]


async def load(t, case):
    """Stop, load and fill each tile of the case, then OWN and LOOP. Leaves
    every thread stopped and CORESEL at tile 0. A chip with fewer than two
    tiles or without LOOP (front-end version 1) is refused."""
    h = kh.KeyerHost(t)
    n, ver = await h.mcid()
    if n < 2 or ver < 2:
        raise kh.KeyerError("this case needs Keyer-N with crossbar v2 (MCID says %d tiles, front end %d)"
                            % (n, ver))
    for k, tile in sorted(case["tiles"].items()):
        hk = kh.KeyerHost(t, core=k)
        await hk.stop()
        await hk.load_program(image(tile["fw"], case["clk_hz"]))
        await hk.fifo_clear(0xF)
        await hk.push(0, tile["inbox"])
    await h.coresel(1 << CARD)
    if await h.own(case["own"]) != case["own"]:
        raise kh.KeyerError("OWN did not read back")
    if (await h.loop(case["loop"]))[:len(case["loop"])] != case["loop"]:
        raise kh.KeyerError("LOOP did not read back")
    return h


async def start(t, case):
    """Thread 0 of every tile in case["start"], in the same cycle (16.2),
    then CORESEL back to tile 0."""
    h = kh.KeyerHost(t)
    await h.coresel(case["start"])
    await h.run(1)
    await h.coresel(1 << CARD)


async def outboxes(t, case):
    """{tile: thread 0's outbox}, as much as each holds now."""
    return {k: await kh.KeyerHost(t, core=k).pop(0) for k in sorted(case["tiles"])}


def outbox_problems(got, case):
    return ["tile %d outbox %s, expected %s" % (k, bytes(got.get(k, [])).hex(" "), bytes(v).hex(" "))
            for k, v in sorted(case["outbox"].items()) if list(got.get(k, [])) != list(v)]


def run_board(case, args):
    t = kh.SerialTransport(args.serial, clock_hz=int(args.clock))
    try:
        kh.run_sync(kh.KeyerHost(t).reset())
        kh.run_sync(load(t, case))
        env = dict(os.environ, KEYER_WF_WORKSPACE=os.environ.get("KEYER_WF_WORKSPACE", bc.WORKSPACE))
        cap = subprocess.Popen(["bash", os.path.join(HERE, "wf_capture.sh"), NAME, str(args.seconds),
                                str(int(args.rate))], cwd=ROOT, env=env)
        time.sleep(args.lead)
        kh.run_sync(start(t, case))
        if cap.wait() != 0:
            raise bc.BenchError("the capture failed (captures/wf/%s.status)" % NAME)
        out = kh.run_sync(outboxes(t, case))
    finally:
        t.close()
    return os.path.join(ROOT, "captures", "wf", NAME + ".csv"), out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--serial")
    src.add_argument("--csv")
    ap.add_argument("--clock", type=float, default=bc.BENCH_CLOCK)
    ap.add_argument("--seconds", type=float, default=10)
    ap.add_argument("--rate", type=float, default=1_000_000)
    ap.add_argument("--lead", type=float, default=8)
    a = ap.parse_args(argv)
    clk = int(a.clock)
    path = a.csv
    try:
        case = loop_case(clk)
        probs = []
        if not a.csv:
            path, out = run_board(case, a)
            for k, v in sorted(out.items()):
                print("outbox tile %d: %s" % (k, bytes(v).hex(" ")))
            probs = outbox_problems(out, case)
        bc.judge_csv(case, path, clk)
    except (bc.BenchError, kh.KeyerError, ad3_capture.Ad3Error, pj.SigrokError, OSError) as e:
        print("sle44xx_loop: %s" % e)
        return 2
    except AssertionError as e:
        print("sle44xx_loop FAIL on the bench recording %s: %s" % (path, e))
        return 1
    if probs:
        print("sle44xx_loop FAIL: the wire decodes, but %s" % "; ".join(probs))
        return 1
    tail = "; the outboxes are right" if a.serial else ""
    print("sle44xx_loop PASS: %s decoded by sigrok, as on the RTL%s" % (path, tail))
    return 0


if __name__ == "__main__":
    sys.exit(main())
