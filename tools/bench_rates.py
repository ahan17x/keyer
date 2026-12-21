"""Margins measured on real parts (docs/BENCH.md 8.2 and 8.3): the fastest
I2C clock the bench's SSD1306 accepts, and how far the WS2812 stick's bit
timing can move before the stick misreads.

    python3 tools/bench_rates.py --serial PORT --clock 50e6 --build TAG oled
    python3 tools/bench_rates.py --serial PORT --clock 50e6 --build TAG ws
    python3 tools/bench_rates.py --clock 50e6 table      # what each step puts on the wire (model)

Both runs step one timing at a time and ask Ahan, after each step, whether
the part shows what it should (y or n): the chip cannot read the display
or the LEDs back. A step whose answer is n is repeated once, with the step
before it, before the run stops. Every answer is saved, with the steps'
timing, the build and the date, to captures/bench/NAME.json.

What each step puts on the wire is not measured by the AD3 (its Record
mode samples at about 1 MS/s, too slow for 40 ns steps): it is the golden
model's cycle count of the same firmware at the same clock (`table`), and
the FPGA runs that design cycle for cycle on its 50 MHz crystal.

oled: fw/i2c_master.s with I2C_Q (a third of a bit, in cycles) stepped
down (I2C_QS), the rate of each step its SCL period on the model, each step
the whole start-up of tools/bench.py (init, window, frame) with the text
"RATE n KHZ" and the step's number. A step passes when every write is
ACKed and Ahan sees exactly that text. The SSD1306's datasheet promises
400 kHz (tcycle at least 2.5 us, FACTS_PROTOCOLS B3).

ws: fw/ws2812.s with WS_T0H_NS stepped up from 400 ns (T1H 800 ns), then
WS_T1H_NS stepped down from 800 ns (T0H 400 ns), in 40 ns steps (2 cycles
at 50 MHz; the firmware rounds to even cycles), the bit period 1250 ns.
Each step lights the first 4 LEDs (the frame must fit the 16-byte inbox
before the start, BENCH 6.3) with one pattern: for the T0H sweep, dim blue
(G 0, R 0, B 8: almost every bit a 0, so a 0 read as 1 lights another
colour); for the T1H sweep, dim white (0F 0F 0F: half the bits are 1s, so
a 1 read as 0 dims or blanks an LED). The datasheet's windows are T0H
0.40 us and T1H 0.80 us, each within 150 ns (FACTS O1).

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bench  # noqa: E402

I2C_QS = (167, 80, 50, 40, 30, 24, 20, 16, 13, 10, 8, 6, 4, 3, 1)     # I2C_Q, a third of a bit
WS_STEP_NS = 40
WS_PIN = 18                                   # uo2, the stick's DIN
LEDS = 4                                      # 2 + 12 bytes: the frame fits the 16-byte inbox (BENCH 6.3)
OUT_DIR = os.path.join(HERE, "..", "captures", "bench")


def assemble(name, clock_hz, **syms):
    import keyerasm
    with open(os.path.join(bench.FW, name)) as f:
        words, s, _ = keyerasm.assemble(f.read(), symbols=dict(CLK_HZ=int(clock_hz), **syms))
    return keyerasm.to_list(words, size=max(words) + 1), s


# ---- what a step puts on the wire, from the golden model -----------------------------

def _machine(words):
    import keyersim
    m = keyersim.Machine()
    m.load(words + [0] * (256 - len(words)))
    m.host_run(0, True)
    return m


def _edges(m, pin, cycles, inbox, ext=None):
    """Run, feeding the inbox; returns the (cycle, level) changes of a pad."""
    import protomodels as pm
    feed = pm.HostFeeder(0, inbox)
    out, prev = [], None

    def oc(mm):
        nonlocal prev
        feed.on_cycle(mm)
        if ext is not None:
            ext.on_cycle(mm)
        v = (mm.pad() >> pin) & 1
        if v != prev:
            out.append((mm.cycle, v))
            prev = v
    m.run(cycles, oc)
    return out


def i2c_step(clock_hz, q):
    """SCL on the model for one 4-byte write at I2C_Q = q: (median period,
    shortest high, shortest low) in cycles."""
    import protomodels as pm
    words, _ = assemble("i2c_master.s", clock_hz, I2C_Q=q)
    m = _machine(words)
    dev = pm.I2cSlaveModel(scl=2, sda=3, address=bench.OLED_ADDR, min_high=1, min_low=1)
    e = _edges(m, 2, 200_000, bench.i2c_write(bench.OLED_ADDR, [0, 0xAE, 0xAF]), dev)
    if dev.errors or dev.transfers != [("w", 0, [0xAE, 0xAF])]:      # the model: (w, first byte, the rest)
        raise RuntimeError("I2C_Q %d: the model device got %s, errors %s" % (q, dev.transfers, dev.errors[:3]))
    rises = [c for c, v in e if v == 1][1:]
    falls = [c for c, v in e if v == 0]
    per = sorted(b - a for a, b in zip(rises, rises[1:]))
    hi = min(min(f for f in falls if f > r) - r for r in rises if any(f > r for f in falls))
    lo = min(min(r for r in rises if r > f) - f for f in falls if any(r > f for r in rises))
    return per[len(per) // 2], hi, lo


def ws_step(clock_hz, t0h_ns, t1h_ns):
    """High times of a 0 and of a 1 on the model (cycles), one LED of 0F 0F 0F."""
    words, _ = assemble("ws2812.s", clock_hz, WS_T0H_NS=t0h_ns, WS_T1H_NS=t1h_ns)
    m = _machine(words)
    e = _edges(m, WS_PIN, 60_000, [3, 0, 0x0F, 0x0F, 0x0F])
    highs = [b[0] - a[0] for a, b in zip(e, e[1:]) if a[1] == 1]
    return min(highs), max(highs)


def ws_steps():
    """[(sweep, T0H ns, T1H ns)]: T0H up from 400 to 720, then T1H down
    from 800 to 480 (the firmware keeps T1H at least one 2-cycle tick
    above T0H)."""
    out = [("t0h", t, 800) for t in range(400, 760, WS_STEP_NS)]
    out += [("t1h", 400, t) for t in range(800, 440, -WS_STEP_NS)]
    return out


def table(clock_hz):
    ns = 1e9 / clock_hz
    lines = ["I2C (fw/i2c_master.s at %.0f MHz): I2C_Q, SCL period, rate, shortest high / low" % (clock_hz / 1e6)]
    for q in I2C_QS:
        per, hi, lo = i2c_step(clock_hz, q)
        lines.append("  Q %3d  %4d cycles  %7.1f kHz  %6.0f / %6.0f ns" % (q, per, clock_hz / per / 1e3, hi * ns, lo * ns))
    lines.append("WS2812 (fw/ws2812.s): sweep, asked T0H / T1H ns, produced T0H / T1H ns")
    for sw, a, b in ws_steps():
        h0, h1 = ws_step(clock_hz, a, b)
        lines.append("  %s  %4d / %4d  ->  %6.0f / %6.0f" % (sw, a, b, h0 * ns, h1 * ns))
    return "\n".join(lines)


# ---- on the board ---------------------------------------------------------------------

def ask(question, answer=None):
    if answer is not None:
        return answer(question)
    while True:
        a = input(question + " [y/n] ").strip().lower()
        if a in ("y", "n"):
            return a == "y"


async def _setup(host, words):
    await host.reset()
    await host.stop()
    n, _ = await host.mcid()
    if n:
        import keyerhost as kh
        await host.own([1] * kh.OWN_BYTES)        # every pin to tile 0
    await host.load_program(words)


async def oled_once(host, clock_hz, q, khz, step):
    import keyerhost as kh
    words, _ = assemble("i2c_master.s", clock_hz, I2C_Q=q)
    await _setup(host, words)
    stream, n = bench.oled_stream("RATE %d KHZ\nSTEP %d" % (khz, step))
    first = min(len(stream), kh.FIFO_DEPTH)
    await host.push(0, stream[:first])
    await host.run(1)
    await host.push(0, stream[first:])
    st = await host.pop(0, n, wait=True)
    await host.stop()
    return st


async def ws_once(host, clock_hz, t0h, t1h, grb):
    import keyerhost as kh
    words, _ = assemble("ws2812.s", clock_hz, WS_T0H_NS=t0h, WS_T1H_NS=t1h)
    await _setup(host, words)
    frame = [3 * LEDS, 0] + list(grb) * LEDS
    assert len(frame) <= kh.FIFO_DEPTH
    await host.push(0, frame)                 # the whole frame before the start: no underrun
    await host.run(1)
    st = await host.pop(0, 1, wait=True)
    await host.stop()
    return st[0]


def run_oled(host, clock_hz, answer=None, log=print):
    import keyerhost as kh
    res = []
    rates = [(q, int(round(clock_hz / i2c_step(clock_hz, q)[0] / 1e3))) for q in I2C_QS]
    for i, (q, k) in enumerate(rates):
        st = kh.run_sync(oled_once(host, clock_hz, q, k, i))
        acked = not any(st)
        ok = acked and ask("step %d: does the display show exactly RATE %d KHZ / STEP %d?" % (i, k, i), answer)
        res.append(dict(i2c_q=q, khz=k, step=i, acked=acked, status=list(st), seen=ok))
        log("  %5d kHz: %s" % (k, "ok" if ok else ("NACK %s" % st if not acked else "not shown right")))
        if not ok:
            if i:                                   # once more, the step before and this one
                again = []
                for j in (i - 1, i):
                    qq, kk = rates[j]
                    st2 = kh.run_sync(oled_once(host, clock_hz, qq, kk, j))
                    ok2 = not any(st2) and ask("again, step %d: RATE %d KHZ / STEP %d right?" % (j, kk, j), answer)
                    again.append(dict(i2c_q=qq, khz=kk, ok=ok2, status=list(st2)))
                res[-1]["repeat"] = again
            break
    return res


def run_ws(host, clock_hz, answer=None, log=print):
    res = []
    patterns = {"t0h": ((0, 0, 8), "dim blue"), "t1h": ((0x0F, 0x0F, 0x0F), "dim white")}
    stopped = set()
    for sw, a, b in ws_steps():
        if sw in stopped:
            continue
        grb, what = patterns[sw]
        st = kh_run(ws_once(host, clock_hz, a, b, grb))
        ok = st == 0 and ask("T0H %d ns, T1H %d ns: are all %d LEDs %s, none another colour?" % (a, b, LEDS, what), answer)
        res.append(dict(sweep=sw, t0h_ns=a, t1h_ns=b, status=st, seen=ok))
        log("  %s T0H %d T1H %d: %s" % (sw, a, b, "ok" if ok else "misread"))
        if not ok:
            prev = [r for r in res if r["sweep"] == sw and r["seen"]]
            again = []
            for r in prev[-1:] + [res[-1]]:
                st2 = kh_run(ws_once(host, clock_hz, r["t0h_ns"], r["t1h_ns"], grb))
                again.append(dict(t0h_ns=r["t0h_ns"], t1h_ns=r["t1h_ns"], ok=st2 == 0 and ask(
                    "again, T0H %d T1H %d: all %s?" % (r["t0h_ns"], r["t1h_ns"], what), answer)))
            res[-1]["repeat"] = again
            stopped.add(sw)
    return res


def kh_run(coro):
    import keyerhost as kh
    return kh.run_sync(coro)


def save(name, clock_hz, build, results):
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, name + ".json")
    with open(path, "w") as f:
        json.dump(dict(date=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                       clock_hz=clock_hz, build=build, results=results), f, indent=1)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--serial")
    ap.add_argument("--clock", type=float, default=50e6)
    ap.add_argument("--build", default="", help="the hardware tag and the FPGA build's commit (BENCH 8.0)")
    ap.add_argument("what", choices=("oled", "ws", "table"))
    a = ap.parse_args(argv)
    clk = int(a.clock)
    if a.what == "table":
        print(table(clk))
        return 0
    if not a.serial or not a.build:
        ap.error("--serial and --build are needed on the board")
    import keyerhost as kh
    host = kh.KeyerHost(kh.SerialTransport(a.serial, clock_hz=clk), poll_limit=200000)
    res = run_oled(host, clk) if a.what == "oled" else run_ws(host, clk)
    print("saved %s" % save("oled_rate" if a.what == "oled" else "ws_margin", clk, a.build, res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
