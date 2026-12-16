"""Judge for catalogue protocol 22, `aud`: the branch trace output of the
Renesas/Hitachi SH Advanced User Debugger (AUD), as in the SH7058 hardware
manual REJ09B0046-0300H section 20.3 and table 27.17 (FACTS_PROTOCOLS
SK22.1, K22.1 to K22.13).

Keyer plays the microcontroller: the host gives it 32-bit branch destination
addresses, and it puts each on the trace port the way an SH7058 does
(command nibble 10xx with the size chosen against the previous address, then
the address nibbles low first while nAUDSYNC is low, 0011 while idle), with
AUDCK running continuously at the chip's peripheral clock, 10 to 20 MHz.

Pins (bench set, F-007): AUDCK uo5, nAUDSYNC uo6, AUDATA0..3 on uio4..7
(push-pull, driven). The decoder samples on AUDCK rising edges.

The AUD clock has no slower allowed rate (it is the chip's peripheral clock,
K22.2), so there is no RTL_CLK_HZ and the bench analyser at 1 MS/s cannot
record it (report.md).
"""

import bisect
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "aud.s"
CK = 16 + 5               # uo5: AUDCK
SYNC = 16 + 6             # uo6: nAUDSYNC (low while an address is output)
DATA = (4, 5, 6, 7)       # uio4..7: AUDATA0..AUDATA3
PINS = {"audck": CK, "naudsync": SYNC, "audata0": 4, "audata1": 5, "audata2": 6, "audata3": 7}
STACK = ["aud:audck=audck:naudsync=naudsync:audata3=audata3:audata2=audata2"
         ":audata1=audata1:audata0=audata0"]

IDLE = 0x3                # K22.6: AUDATA while no address is output
CK_MIN_NS, CK_MAX_NS = 50.0, 100.0   # K22.2: tBTCYC = tcyc, 50 to 100 ns
DUTY_MIN, DUTY_MAX = 0.40, 0.60      # K22.3: tBTCKW
DELAY_MAX_NS = 40.0                  # K22.4: tBTDD, tBTSD
LEAD_IDLE = 2                        # idle nibbles before the first frame (K22.6, figure 20.2)
EPS = 1e-6


# ---------------------------------------------------------------- the standard

def size_code(last, addr):
    """K22.8: the two low bits of the command nibble, from the comparison of
    the address with the previous fully output one."""
    x = (last ^ addr) & 0xFFFFFFFF
    if x >> 4 == 0:
        return 0
    if x >> 8 == 0:
        return 1
    if x >> 16 == 0:
        return 2
    return 3


NIBBLES = (1, 2, 4, 8)


def addresses(seed=22, n=8):
    """Branch destinations that use all four sizes (the size is recomputed
    by size_code from the standard, not taken from here)."""
    rng = random.Random(seed)
    last = 0
    out = []
    kinds = [3, 0, 1, 2, 3, 1, 0, 2] + [rng.randrange(4) for _ in range(max(0, n - 8))]
    for k in kinds[:n]:
        if k == 0:
            a = (last & ~0xF) | rng.randrange(16)
        elif k == 1:
            a = (last & ~0xFF) | ((((last >> 4) ^ rng.randrange(1, 16)) & 0xF) << 4) | rng.randrange(16)
        elif k == 2:
            a = (last & ~0xFFFF) | ((((last >> 8) ^ rng.randrange(1, 256)) & 0xFF) << 8) | rng.randrange(256)
        else:
            a = last
            while (a ^ last) >> 16 == 0:
                a = rng.randrange(1 << 32)
        a &= 0xFFFFFFFF
        out.append(a)
        last = a
    return out


def host_bytes(addrs):
    """Host interface: each address is four bytes, least significant first."""
    out = []
    for a in addrs:
        out += [(a >> (8 * i)) & 0xFF for i in range(4)]
    return out


def stream(addrs, lead=LEAD_IDLE + 1, gap=1, tail=3, force=None):
    """[(sync, nibble), ...] one per AUDCK period: what an SH7058 outputs
    (`force` replaces the size code, for a wrong copy)."""
    s = [(1, IDLE)] * lead
    last = 0
    for i, a in enumerate(addrs):
        code = size_code(last, a) if force is None else force
        s.append((1, 0x8 | code))
        s += [(0, (a >> (4 * k)) & 0xF) for k in range(NIBBLES[code])]
        s += [(1, IDLE)] * (gap if i + 1 < len(addrs) else tail)
        last = a
    return s


def model_edges(addrs, period, high, delay, start=10, **kw):
    """The judge's own waveform: AUDCK rises every `period` cycles from
    `start`, high for `high` cycles; AUDATA and nAUDSYNC change `delay`
    cycles after each rise. The first rise samples the levels set at cycle 1.
    Returns ({name: edges}, t_end)."""
    st = stream(addrs, **kw)
    sig = {n: [(0, 0)] for n in PINS}

    def put(name, c, v):
        e = sig[name]
        if e[-1][1] != v:
            e.append((c, v))

    def drive(c, sv):
        sync, nib = sv
        put("naudsync", c, sync)
        for i in range(4):
            put("audata%d" % i, c, (nib >> i) & 1)

    drive(1, st[0])
    for k in range(len(st) + 1):
        r = start + k * period
        put("audck", r, 1)
        put("audck", r + high, 0)
        if k + 1 < len(st):
            drive(r + delay, st[k + 1])
    t_end = start + (len(st) + 1) * period
    put("audck", t_end, 1)
    return sig, t_end + 1


# ---------------------------------------------------------------- checks

def level_at(edges, c):
    v = edges[0][1]
    for cc, vv in edges:
        if cc > c:
            break
        v = vv
    return v


def analyse(sig, clk_hz, t_end=None):
    """Check a recording ({name: edges}) against the standard. Returns
    (addresses read from the frames, problems). `t_end` (the end of the
    recording) adds the check that AUDCK is still running there."""
    ns = lambda c: c * 1e9 / clk_hz  # noqa: E731
    probs = []
    ck = sig["audck"]
    rises = [c for (c, v), (_, pv) in zip(ck[1:], ck) if v == 1 and pv == 0]
    if ck[0][1] == 1 and ck[0][0] > 0:
        rises.insert(0, ck[0][0])
    falls = [c for (c, v), (_, pv) in zip(ck[1:], ck) if v == 0 and pv == 1]
    if len(rises) < 2:
        return [], ["AUDCK (uo5) rises %d times: no running clock" % len(rises)]
    # K22.2, K22.3: every period 50..100 ns, high 40..60 % of it.
    for r0, r1 in zip(rises, rises[1:]):
        p = r1 - r0
        if not (CK_MIN_NS - EPS <= ns(p) <= CK_MAX_NS + EPS):
            probs.append("AUDCK period %d cycles (%.1f ns) at cycle %d, outside 50..100 ns" % (p, ns(p), r0))
            continue
        f = [x for x in falls if r0 < x < r1]
        if len(f) != 1:
            probs.append("AUDCK has %d falling edges in the period at cycle %d" % (len(f), r0))
            continue
        duty = (f[0] - r0) / p
        if not (DUTY_MIN - EPS <= duty <= DUTY_MAX + EPS):
            probs.append("AUDCK high %d of %d cycles (%.0f %%) at cycle %d, outside 40..60 %%"
                         % (f[0] - r0, p, 100 * duty, r0))
    if t_end is not None and ns(t_end - rises[-1]) > CK_MAX_NS + EPS:
        probs.append("AUDCK stopped: last rise at cycle %d, recording ends at %d" % (rises[-1], t_end))
    # K22.4: AUDATA and nAUDSYNC change after a rise, within 40 ns of it.
    for name in ["naudsync"] + ["audata%d" % i for i in range(4)]:
        for c, _ in sig[name][1:]:
            if c < rises[0]:
                continue
            r = rises[bisect.bisect_right(rises, c) - 1]
            d = c - r
            if d < 1 or ns(d) > DELAY_MAX_NS + EPS:
                probs.append("%s changes %d cycles (%.1f ns) after the AUDCK rise at cycle %d; "
                             "allowed 1 cycle to 40 ns" % (name, d, ns(d), r))
    if len(probs) > 20:
        probs = probs[:20] + ["..."]
    # The nibble stream, sampled at each rise (as the decoder does).
    samp = []
    for r in rises:
        nib = sum(level_at(sig["audata%d" % i], r) << i for i in range(4))
        samp.append((r, level_at(sig["naudsync"], r), nib))
    got = []
    last = 0
    i = 0
    idle_run = 0
    first = True
    while i < len(samp):
        r, s, n = samp[i]
        if s == 1 and n == IDLE:
            idle_run += 1
            i += 1
            continue
        if s == 0:
            probs.append("nAUDSYNC low outside a frame at the rise at cycle %d" % r)
            i += 1
            continue
        if n & 0xC != 0x8:
            probs.append("AUDATA %s with nAUDSYNC high at cycle %d: neither 0011 nor 10xx" % (format(n, "04b"), r))
            i += 1
            continue
        if first and idle_run < LEAD_IDLE:
            probs.append("first frame at cycle %d after %d idle nibbles; at least %d wanted"
                         % (r, idle_run, LEAD_IDLE))
        first = False
        code = n & 3
        k = NIBBLES[code]
        body = samp[i + 1:i + 1 + k]
        if len(body) < k or any(b[1] != 0 for b in body):
            low = next((j for j, b in enumerate(body) if b[1] != 0), len(body))
            probs.append("frame at cycle %d: %d address nibbles with nAUDSYNC low, %d wanted"
                         % (r, low, k))
            i += 1
            idle_run = 0
            continue
        nxt = samp[i + 1 + k] if i + 1 + k < len(samp) else None
        if nxt is None:
            probs.append("frame at cycle %d not followed by a clock edge" % r)
        elif not (nxt[1] == 1 and nxt[2] == IDLE):
            probs.append("frame at cycle %d not followed by 0011 with nAUDSYNC high (K22.11)" % r)
        mask = (1 << (4 * k)) - 1
        val = sum(b[2] << (4 * j) for j, b in enumerate(body))
        a = (last & ~mask & 0xFFFFFFFF) | val
        want = size_code(last, a)
        if code != want:
            probs.append("frame at cycle %d for 0x%08X: command 10%s, the standard gives 10%s (K22.8)"
                         % (r, a, format(code, "02b"), format(want, "02b")))
        got.append(a)
        last = a
        i += 1 + k
        idle_run = 0
    return got, probs


def decoded(vcd):
    """(addresses, problems): what sigrok's aud reads, and any annotation
    that is not an address (the decoder has none, so this stays empty
    unless it changes)."""
    anns = pj.decode(vcd, STACK)
    out, probs = [], []
    for a in anns:
        if a.text.startswith("0x") and len(a.text) == 10:
            out.append(int(a.text, 16))
        else:
            probs.append(a)
    return out, probs


def fmt(addrs):
    return " ".join("0x%08X" % a for a in addrs)


# ---------------------------------------------------------------- running

def fw_file():
    p = pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s does not exist: the firmware has not been written yet" % p)
    return p


def run_cycles(nbytes, clk_hz):
    """The host's bytes (one per HOST_GAP cycles), then 100 us: a frame is at
    most 10 AUDCK periods, 1 us at 10 MHz, so the firmware has about 10 us
    per address to finish."""
    return nbytes * pj.HOST_GAP + clk_hz // 10_000


def run_fw(clk_hz, path=None, addrs=None):
    addrs = addrs or addresses()
    rig = pj.Rig(path or fw_file(), clk_hz)
    data = host_bytes(addrs)
    rig.send(data)
    rig.run(cycles=run_cycles(len(data), clk_hz))
    return rig, addrs


def recording(rig):
    return {n: rig.edges(p) for n, p in PINS.items()}


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_aud_fits(clk_hz):
    _, _, words = pj.assemble(fw_file(), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(fw_file(), clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_aud_decodes(clk_hz, tmp_path):
    rig, sent = run_fw(clk_hz)
    got, probs = decoded(rig.vcd(tmp_path / "aud.vcd", PINS))
    assert not probs, probs[:5]
    assert got == sent, "sent %s, sigrok read %s" % (fmt(sent), fmt(got))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_aud_timing(clk_hz):
    """What the decoder does not check (K22.2 to K22.11): AUDCK runs
    continuously at 50..100 ns with 40..60 % duty; AUDATA and nAUDSYNC
    change 1 cycle to 40 ns after a rise; 0011 while idle; each frame is
    10xx with the size the standard chooses, then the nibbles low first,
    then 0011."""
    rig, sent = run_fw(clk_hz)
    got, probs = analyse(recording(rig), clk_hz, t_end=rig.cycle)
    assert not probs, "\n".join(probs)
    assert got == sent, "sent %s, the edges carry %s" % (fmt(sent), fmt(got))


@pj.need_sigrok()
def test_aud_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, sent = run_fw(clk)
    rec = recording(rig)
    ck = rec["audck"]
    rises = [c for (c, v), (_, pv) in zip(ck[1:], ck) if v == 1 and pv == 0]
    first = next((r for r in rises if level_at(rec["naudsync"], r) == 0), None)
    assert first is not None, "no address nibble on the trace port"
    broken = pj.invert(rec["audata0"], first, first + 1)    # the first address nibble's bit 0
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"audata0": broken}))
    assert got != sent


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz,period,high,delay", [
    (60_000_000, 6, 3, 2),     # 10 MHz, data 33 ns after the rise
    (60_000_000, 4, 2, 1),     # 15 MHz
    (60_000_000, 5, 3, 2),     # 12 MHz, 60 % duty
    (50_000_000, 5, 2, 2),     # 10 MHz, 40 % duty, data 40 ns after the rise
    (50_000_000, 4, 2, 1),     # 12.5 MHz
])
def test_aud_selfcheck_model(clk_hz, period, high, delay, tmp_path):
    sent = addresses()
    sig, t_end = model_edges(sent, period, high, delay)
    got, probs = analyse(sig, clk_hz, t_end)
    assert not probs, probs
    assert got == sent
    got, probs = decoded(pj.write_vcd(tmp_path / "m.vcd", clk_hz, sig, t_end))
    assert got == sent and not probs, (fmt(got), probs)
    # broken copy: bit 0 of the first address nibble
    first = 10 + (LEAD_IDLE + 2) * period
    assert level_at(sig["naudsync"], first) == 0
    bad = dict(sig, audata0=pj.invert(sig["audata0"], first, first + 1))
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk_hz, bad, t_end))
    assert got != sent
    got, probs = analyse(bad, clk_hz, t_end)
    assert got != sent or probs


@pytest.mark.parametrize("clk_hz,period,high,delay,why", [
    (60_000_000, 7, 3, 2, "period"),     # 117 ns: slower than 10 MHz
    (50_000_000, 6, 3, 2, "period"),     # 120 ns
    (60_000_000, 6, 2, 1, "high"),       # 33 % duty
    (60_000_000, 6, 4, 1, "high"),       # 67 % duty
    (60_000_000, 6, 3, 3, "after the AUDCK rise"),   # 50 ns data delay
    (60_000_000, 6, 3, 0, "after the AUDCK rise"),   # change at the rise itself
])
def test_aud_selfcheck_limits(clk_hz, period, high, delay, why):
    """The timing check refuses a waveform just outside each limit."""
    sent = addresses()
    sig, t_end = model_edges(sent, period, high, delay)
    _, probs = analyse(sig, clk_hz, t_end)
    assert any(why in p for p in probs), probs


@pj.need_sigrok()
def test_aud_selfcheck_size(tmp_path):
    """Always sending 32-bit frames decodes the same in sigrok but is not
    what the standard outputs: the format check catches it."""
    clk = pj.CLOCKS[0]
    sent = addresses()
    sig, t_end = model_edges(sent, 6, 3, 2, force=3)
    got, _ = decoded(pj.write_vcd(tmp_path / "s.vcd", clk, sig, t_end))
    assert got == sent
    _, probs = analyse(sig, clk, t_end)
    assert any("K22.8" in p for p in probs), probs


@pj.need_sigrok()
def test_aud_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, sent = run_fw(pj.CLOCKS[0], str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert got != sent
    _, probs = analyse(recording(rig), pj.CLOCKS[0], t_end=rig.cycle)
    assert probs


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py): four addresses, one of each size, preloaded
    in thread 0's inbox. AUDCK must run at 10 to 20 MHz at every clock (it is
    the SH7058's peripheral clock, K22.2), so there is no slower RTL clock,
    and the bench analyser at 1 MS/s cannot record it: on the bench this
    check fails by construction (report.md)."""
    clk = clk_hz
    msg = [0x06001234, 0x06001239, 0x060012A7, 0x0600BEEF]   # sizes 32, 4, 8, 16 bits

    def check(rig):
        rec = {n: rig.edges(p) for n, p in PINS.items()}
        got, probs = analyse(rec, rig.clk_hz)
        assert not probs, "\n".join(probs)
        assert got == msg, "sent %s, the edges carry %s" % (fmt(msg), fmt(got))
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, probs = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert not probs, probs[:5]
        assert got == msg, "sent %s, sigrok read %s" % (fmt(msg), fmt(got))

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=host_bytes(msg), models=[],
                cycles=4000, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_aud_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw_file(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
