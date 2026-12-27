"""The bench's SSD1306 written at I2C Fast-mode, 400 kHz asked, with the
rate measured on the wire (docs/BENCH.md 8.14).

    python3 tools/bench_i2c400.py --serial PORT --build "BUILD" [--clock 50e6]
    python3 tools/bench_i2c400.py --judge bench_results/i2c400      (again, from the saved files)

fw/i2c_master.s built with -D I2C_HZ=400000 on tile 0 writes the display's
start-up, window and a full frame of TEXT (tools/bench.py's oled_stream),
fed from the Mac as it goes. Tile 1 sends one WS2812 frame just before
it: its first rise triggers the AD3's buffer (25 MS/s, 32 Ki samples,
1.31 ms, tools/wf/keyer_stick.dwf3work), which therefore holds the first
I2C writes at 40 ns a sample. Record mode's 1 MS/s cannot show a 2.5 us
clock, so the rest of the frame is not recorded: for it the evidence is
the firmware's status byte of every write (0: every byte ACKed) and the
display itself.

A run passes when
1. every write's status is 0 (the real display ACKed every byte);
2. sigrok's `i2c` reads in the buffer the START, the address and at least
   MIN_BYTES data bytes, in order the first ones sent, each followed by
   ACK, no warning (the first write is longer than the 16-byte inbox, so
   its STOP comes after the buffer's 1.31 ms);
3. SCL in the buffer, between rises inside a byte: the median period is
   not below 2500 ns (never above 400 kHz) and not more than RISE_NS above
   the golden model's period of the same build (126 cycles, 2520 ns, at
   50 MHz; 150 cycles, 2500 ns, at 60 MHz), SCL high is at least 600 ns
   and SCL low at least 1300 ns. The firmware counts SCL's high time from
   the cycle it reads the line high (clock stretching needs that), so on a
   real bus each period is longer than the model's by the time the
   pull-ups take to raise SCL. RISE_NS (250 ns) is this bench's allowance
   for that, not a figure from a standard; the measured excess is printed;
4. Ahan sees TEXT on the display.

The model's period is measured here on the golden model's pads, not
taken from the firmware's arithmetic. The display's own limit is a clock
cycle of at least 2.5 us (FACTS_PROTOCOLS B3).

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import datetime
import json
import os
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bench  # noqa: E402
import bench_devices as bd  # noqa: E402
import bench_results as br  # noqa: E402
import keyerhost as kh  # noqa: E402
import proto_judge as pj  # noqa: E402

RUN = "i2c400"
CLOCK = 50_000_000
I2C_HZ = 400_000
TEXT = "I2C FAST MODE\n400 KHZ ASKED\nMEASURED BY AD3"
NAME = "i2c400_buf"
MIN_PERIOD_NS = 2500.0        # 400 kHz; also the SSD1306's shortest clock cycle (FACTS_PROTOCOLS B3)
MIN_HIGH_NS, MIN_LOW_NS = 600.0, 1300.0
RISE_NS = 250.0               # this bench's allowance for the pull-ups' rise, on top of the model's period
MIN_BYTES = 8                 # data bytes sigrok must read in the buffer
BYTE_GAP = 1.6                # a gap between rises longer than this many median periods ends a byte


class I2c400Error(Exception):
    pass


def program(clock_hz):
    import keyerasm
    with open(os.path.join(bench.FW, "i2c_master.s")) as f:
        words, syms, _ = keyerasm.assemble(f.read(), symbols={"CLK_HZ": int(clock_hz), "I2C_HZ": I2C_HZ})
    return keyerasm.to_list(words, size=max(words) + 1), syms


def model_period(clock_hz):
    """(period, high, low) of SCL in cycles on the golden model, one write to
    a model display, inside a byte."""
    import bench_rates
    import protomodels as pm
    words, _ = program(clock_hz)
    m = bench_rates._machine(words)
    dev = pm.I2cSlaveModel(scl=2, sda=3, address=bench.OLED_ADDR, min_high=1, min_low=1)
    e = bench_rates._edges(m, 2, 200_000, bench.i2c_write(bench.OLED_ADDR, [0, 0xAE, 0xAF]), dev)
    if dev.errors or dev.transfers != [("w", 0, [0xAE, 0xAF])]:
        raise I2c400Error("the model display got %s, errors %s" % (dev.transfers, dev.errors[:3]))
    return scl_stats([(c, v) for c, v in e])


def scl_stats(edges):
    """(median period, shortest high, shortest low) from [(t, level)], the
    periods taken between rises that belong to one byte."""
    rises = [t for t, v in edges[1:] if v == 1]
    falls = [t for t, v in edges[1:] if v == 0]
    gaps = [b - a for a, b in zip(rises, rises[1:])]
    if len(gaps) < 8:
        raise I2c400Error("SCL has %d rises: no byte to measure" % len(rises))
    med = statistics.median(gaps)
    inside = [g for g in gaps if g <= BYTE_GAP * med]
    highs = [min(f for f in falls if f > r) - r for r in rises if any(f > r for f in falls)]
    lows = [min(r for r in rises if r > f) - f for f in falls if any(r > f for r in rises)]
    lows = [x for x in lows if x <= BYTE_GAP * med]
    return statistics.median(inside), min(highs), min(lows), len(inside)


async def prepare(t, p):
    """bench_devices.prepare with tile 0's firmware built for 400 kHz and no tone."""
    host = kh.KeyerHost(t, poll_limit=200000)
    await host.reset()
    n, ver = await host.mcid()
    if n != 3:
        raise I2c400Error("MCID says %d tiles (front end version %d): load the three-core build" % (n, ver))
    own = [0b001] * kh.OWN_BYTES
    own[bd.OWN_UO2] = 0b010
    await host.own(own)
    hs = [kh.KeyerHost(t, core=i, poll_limit=200000) for i in range(2)]
    progs = [program(p["clock_hz"]), bench._program("ws2812.s", p["clock_hz"])]
    for h, (words, _) in zip(hs, progs):
        await h.stop()
        await h.load_program(words)
        await h.fifo_clear(0xF)
    await hs[0].write(kh.R_INBOX0, p["oled"][:kh.FIFO_DEPTH])
    await hs[1].write(kh.R_INBOX0, p["frame"])
    return host, hs


async def go(host, hs, p):
    """Start the stick's tile, then the display's, in one round trip (the stick's first rise is the AD3's
    trigger, and the display's START has to come after it to be in the buffer: the bridge's bytes between
    the two starts take some hundreds of microseconds); feed the display, read every status."""
    await host.batch([bd.sel(0b010), ("w", kh.R_CTRL, [1]), bd.sel(0b001), ("w", kh.R_CTRL, [1])])
    if len(p["oled"]) > kh.FIFO_DEPTH:
        await hs[0].push(0, p["oled"][kh.FIFO_DEPTH:])
    st0 = await hs[0].pop(0, p["oled_writes"], wait=True)
    st1 = await hs[1].pop(0, 1, wait=True)
    await host.batch([bd.sel(0b011), ("w", kh.R_CTRL, [0]), bd.sel(0b001)])
    return dict(oled=list(st0), stick=list(st1))


def buffer_run(t, p):
    host, hs = kh.run_sync(prepare(t, p))
    env = dict(os.environ, KEYER_WF_WORKSPACE=os.path.join(ROOT, "tools", "wf", bd.STICK_WORKSPACE))
    status = os.path.join(ROOT, "captures", "wf", NAME + ".status")
    if os.path.exists(status):
        os.remove(status)
    cap = subprocess.Popen(["bash", os.path.join(HERE, "wf_capture_buf.sh"), NAME, "30"], cwd=ROOT, env=env)
    for _ in range(900):
        if os.path.exists(status) and "armed" in open(status).read():
            break
        if cap.poll() is not None:
            break
        time.sleep(0.1)
    time.sleep(0.5)
    st = kh.run_sync(go(host, hs, p))
    if cap.wait() != 0:
        raise I2c400Error("the buffer capture failed (captures/wf/%s.status)" % NAME)
    return os.path.join(ROOT, "captures", "wf", NAME + ".csv"), st


def judge_buffer(table, p, model):
    """(ok, lines, info) of the buffer: sigrok's reading and SCL's timing."""
    lines, info, ok = [], {}, True
    sp = bd.span(table, bd.DIO_SCL)
    if sp is None:
        return False, ["SCL (DIO 3) never moved in the buffer"], info
    anns = bd._decode(table, {"scl": bd.DIO_SCL, "sda": bd.DIO_SDA}, ["i2c:scl=scl:sda=sda"])
    # The first write is longer than the 16-byte inbox, so the firmware waits for the Mac in the middle of it
    # and its STOP comes after the buffer ends: what is compared is every item sigrok read, in order, with
    # the start of what was sent.
    read = [a.text for a in anns if a.row == "Address/data" and a.text not in ("Write", "Read")]
    want = []
    for addr, data in p["writes"]:
        want += ["Start", "Address write: %02X" % addr, "ACK"]
        for b in data:
            want += ["Data write: %02X" % b, "ACK"]
        want.append("Stop")
    warn = [a.text for a in anns if a.row == "Warnings"]
    nb = sum(1 for x in read if x.startswith("Data write"))
    acks = read.count("ACK")
    good = nb >= MIN_BYTES and read == want[:len(read)] and not warn
    info.update(items=len(read), data_bytes=nb, acks=acks, warnings=warn[:4])
    if good:
        lines.append("sigrok (i2c on DIO 3, 4): the buffer holds the START, the address %02X and the first %d data "
                     "bytes sent, in order, each followed by the display's ACK (%d ACKs), no NACK, no warning"
                     % (p["writes"][0][0], nb, acks))
    else:
        ok = False
        k = next((n for n, (x, y) in enumerate(zip(read, want)) if x != y), min(len(read), len(want)))
        lines.append("sigrok (i2c on DIO 3, 4): NOT as sent: %d items read, %d data bytes, warnings %s; item %d "
                     "read %r, sent %r" % (len(read), nb, warn[:2], k, read[k] if k < len(read) else None,
                                           want[k] if k < len(want) else None))
    e = table.edges_ns(br.channel(table, bd.DIO_SCL))
    try:
        per, hi, lo, n = scl_stats(e)
    except I2c400Error as err:
        return False, lines + [str(err)], info
    ns = 1e9 / p["clock_hz"]
    mper, mhi, mlo = model[0] * ns, model[1] * ns, model[2] * ns
    info.update(period_ns=per, high_ns=hi, low_ns=lo, periods=n, khz=1e6 / per, model_period_ns=mper,
                model_high_ns=mhi, model_low_ns=mlo, sample_ns=1e9 / table.rate)
    lines.append("SCL measured over %d periods inside bytes, at %.0f ns a sample: median period %.0f ns = "
                 "%.1f kHz; shortest high %.0f ns, shortest low %.0f ns"
                 % (n, 1e9 / table.rate, per, 1e6 / per, hi, lo))
    lines.append("the golden model of this build: period %.0f ns = %.1f kHz, high %.0f ns, low %.0f ns; measured "
                 "minus model: %+.0f ns (the pull-ups' rise, which the firmware waits out)"
                 % (mper, 1e6 / mper, mhi, mlo, per - mper))
    bad = []
    if per < MIN_PERIOD_NS:
        bad.append("the period is below %.0f ns: above 400 kHz" % MIN_PERIOD_NS)
    if per > mper + RISE_NS:
        bad.append("the period is more than %.0f ns above the model's" % RISE_NS)
    if hi < MIN_HIGH_NS:
        bad.append("SCL high below %.0f ns" % MIN_HIGH_NS)
    if lo < MIN_LOW_NS:
        bad.append("SCL low below %.0f ns" % MIN_LOW_NS)
    if bad:
        ok = False
        lines.append("timing NOT as required: " + "; ".join(bad))
    return ok, lines, info


def judge_dir(d):
    with open(os.path.join(d, "verdict.json")) as f:
        v = json.load(f)
    p = bd.plan(v["clock_hz"], v["text"])
    table = br.read_csv(os.path.join(d, NAME + ".csv.gz"))
    ok, lines, _ = judge_buffer(table, p, v["model_cycles"])
    for ln in lines:
        print(ln)
    print("buffer %s" % ("OK" if ok else "NOT OK"))
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--serial")
    src.add_argument("--judge", metavar="DIR")
    ap.add_argument("--build", default="")
    ap.add_argument("--clock", type=float, default=CLOCK)
    ap.add_argument("--text", default=TEXT)
    ap.add_argument("--answer", choices=["y", "n"], help="the display question's answer (tests)")
    a = ap.parse_args(argv)
    if a.judge:
        return judge_dir(a.judge)
    clk = int(a.clock)
    out = br.run_dir(RUN, ROOT)
    with br.terminal_log(os.path.join(out, "terminal.log")):
        print("bench_i2c400: BUILD %s, %s, %.0f MHz" % (a.build or "(not given)",
                                                        datetime.datetime.now().isoformat(timespec="seconds"),
                                                        clk / 1e6))
        v = dict(run=RUN, section="BENCH 8.14", build=a.build, clock_hz=clk, text=a.text, i2c_hz=I2C_HZ,
                 date=datetime.datetime.now().isoformat(timespec="seconds"), ok=False)
        try:
            model = model_period(clk)
            ns = 1e9 / clk
            v["model_cycles"] = list(model[:3])
            print("prediction: fw/i2c_master.s with I2C_HZ = %d at %.0f MHz: SCL period %d cycles = %.0f ns = "
                  "%.1f kHz on the golden model (high %.0f ns, low %.0f ns); on the bus, that plus the pull-ups' "
                  "rise, at most %.0f ns more; every write ACKed; the display shows the text"
                  % (I2C_HZ, clk / 1e6, model[0], model[0] * ns, 1e6 / (model[0] * ns), model[1] * ns, model[2] * ns,
                     RISE_NS))
            p = bd.plan(clk, a.text)
            t = kh.open_serial(a.serial, clk)
            try:
                csv, st = buffer_run(t, p)
            finally:
                t.close()
            acked = st["oled"] == [0] * p["oled_writes"]
            v.update(status=st, acked=acked, writes=p["oled_writes"])
            print("the display's %d writes at Fast-mode: %s" % (
                p["oled_writes"], "every one status 0: each byte ACKed" if acked else
                "NOT all ACKed: %s" % [s for s in st["oled"] if s][:8]))
            br.copy_if(os.path.join(ROOT, "captures", "wf", NAME + ".status"), os.path.join(out, NAME + ".status"))
            br.gzip_file(csv, os.path.join(out, NAME + ".csv.gz"))
            ok, lines, info = judge_buffer(br.read_csv(csv), p, model)
            for ln in lines:
                print(ln)
            v.update(buffer_ok=ok, measured=info)
            want = " / ".join(a.text.split("\n"))
            seen = (a.answer or input("Does the display show exactly %s? [y/n] " % want).strip().lower()) == "y"
            print("display: %s" % ("as written (Ahan's answer)" if seen else "NOT as written (Ahan's answer)"))
            v.update(seen=seen, ok=bool(acked and ok and seen))
        except (I2c400Error, kh.KeyerError, br.ResultsError, pj.SigrokError, OSError, ValueError) as e:
            print("i2c400: %s" % e)
            v["error"] = str(e)
        if v.get("measured", {}).get("khz"):
            print("i2c400 %s: SCL measured at %.1f kHz (asked 400 kHz; the model of this build %.1f kHz)"
                  % ("OK" if v["ok"] else "NOT OK", v["measured"]["khz"], 1e6 / v["measured"]["model_period_ns"]))
        else:
            print("i2c400 NOT OK")
        br.save_json(os.path.join(out, "verdict.json"), v)
        print("saved %s/" % br.rel(out, ROOT))
    return 0 if v["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
