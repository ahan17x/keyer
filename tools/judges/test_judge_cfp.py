"""Judge for catalogue protocol T2-38, `cfp`: the management interface of a
CFP optical module over MDIO (IEEE 802.3 Clause 45 frames), judged by
sigrok's `mdio` decoder with `cfp` stacked on it (TASK.md, facts.md).

Keyer is the module (MMD 1 at one port address). The judge models the
host (the station management entity, which drives MDC and the host's
bits of MDIO) and a second CFP module at another port address on the same
bus. Frames: address, write, read and post-read-increment read; Keyer
answers the reads addressed to it with the 16-bit words the host put in
its inbox, and reports the frames addressed to it in its outbox.

Tests:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing clean;
- decodes: sigrok's mdio + cfp read every frame as the script says, with
  no frame error, and the outbox holds the report of every frame to the
  module;
- timing: every change Keyer makes on MDIO falls within 300 ns after an
  MDC rising edge of its own read frames (KT38.12), and it releases MDIO
  after the last data bit;
- broken: an inverted data bit in the recording does not decode the same;
- self-checks without firmware: the judge's own waveform passes, a broken
  copy fails; a firmware that only halts fails.
"""

import collections
import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "cfp.s"
MDC = 11                  # ui3 (pad 11): MDC from the host model
MDIO = 4                  # uio4 (pad 4): MDIO, pulled up, open drain
PINS = {"mdc": MDC, "mdio": MDIO}
STACK = ["mdio:mdc=mdc:mdio=mdio", "cfp"]

F_MDC = 1_000_000         # MDC of the main runs (KT38.7: 100 kHz to 4 MHz)
F_MDC_SHORT = 250_000     # MDC of rtl_case (bench analyser at 1 MS/s)
T_VAL_NS = 300            # module output valid after the MDC rising edge (KT38.12)
OTHER_DLY_NS = 100        # the second module's own output delay
START_NS = 100_000        # the first frame starts 100 us after the run starts
TAIL_NS = 100_000         # the run ends 100 us after the last frame
GAPS_US = (0, 1, 2, 5, 20)
DEVAD = 1                 # KT38.9: a CFP module answers device address 1 only

Frame = collections.namedtuple("Frame", "port dev op data src")   # src: host, keyer, other
OP_ADDR, OP_WRITE, OP_READINC, OP_READ = 0, 1, 2, 3                # the two OP bits (KT38.4)


# ---------------------------------------------------------------- the script

def script(seed=38):
    """(prtad, frames, gaps_us): the module's port address, every frame on
    the bus in order, and the MDC-low gap before each frame."""
    rng = random.Random(seed)
    p = rng.randrange(32)
    q = (p + 1 + rng.randrange(31)) % 32
    fr = []

    def addr(port, a, dev=DEVAD):
        fr.append(Frame(port, dev, OP_ADDR, a, "host"))

    def read(port, data, inc=False, dev=DEVAD):
        fr.append(Frame(port, dev, OP_READINC if inc else OP_READ, data,
                        "keyer" if port == p else "other"))

    def write(port, data, dev=DEVAD):
        fr.append(Frame(port, dev, OP_WRITE, data, "host"))

    nvr = lambda: rng.randrange(256)              # NVR words: upper byte reserved, 0 (KT38.19)
    word = lambda: rng.randrange(65536)
    addr(p, 0x8000)                               # CFP NVR 1: module identifier, then two more
    read(p, 0x000E, inc=True)
    read(p, nvr(), inc=True)
    read(p, nvr())
    addr(p, 0xA000 + rng.randrange(128))          # module VR 1, read twice in place
    read(p, word())
    read(p, 0xFFFF)
    addr(p, 0x8800 + rng.randrange(128))          # user NVR 1 write
    write(p, nvr())
    addr(q, 0x8000)                               # the other module: a CFP2
    read(q, 0x0011)
    addr(p, word(), dev=3)                        # Keyer's port, another device address
    write(p, word(), dev=3)
    addr(p, 0x8000)
    read(p, rng.choice([0x000F, 0x0012, 0x0013, 0x0000]))
    addr(p, 0x847E)                               # vendor NVR 1 into vendor NVR 2
    for _ in range(3):
        read(p, nvr(), inc=True)
    addr(p, 0x9000 + rng.randrange(4096))         # vendor private: cfp shows nothing
    read(p, 0x0000)
    addr(p, 0xA080 + rng.randrange(128))          # MLG VR 1: write, then read back
    w = word()
    write(p, w)
    read(p, w)
    addr(q, 0x8100 + rng.randrange(120))          # the other module, network lane NVR
    read(q, nvr(), inc=True)
    read(q, nvr(), inc=True)
    addr(p, 0x8080 + rng.randrange(120))          # CFP NVR 2 after the other module
    read(p, nvr(), inc=True)
    read(p, word())
    gaps = [rng.choice(GAPS_US) for _ in fr]
    return p, fr, gaps


def host_bytes(prtad, frames):
    """Thread 0's inbox: the port address, then the data word (high byte
    first) of every read addressed to the module."""
    out = [prtad]
    for f in frames:
        if f.src == "keyer":
            out += [f.data >> 8, f.data & 0xFF]
    return out


def expected_outbox(prtad, frames):
    """The module's report: for every frame to its port and device address 1,
    the OP value, then for address and write frames the 16-bit field, high
    byte first."""
    out = []
    for f in frames:
        if f.port == prtad and f.dev == DEVAD:
            out.append(f.op)
            if f.op in (OP_ADDR, OP_WRITE):
                out += [f.data >> 8, f.data & 0xFF]
    return out


def frame_bits(f):
    bits = [1] * 32 + [0, 0, f.op >> 1, f.op & 1]
    bits += [(f.port >> (4 - i)) & 1 for i in range(5)]
    bits += [(f.dev >> (4 - i)) & 1 for i in range(5)]
    bits += [1, 0]
    bits += [(f.data >> (15 - i)) & 1 for i in range(16)]
    return bits


# ---------------------------------------------------------------- waveform

class Schedule:
    """The bus in cycles of clk_hz: events (cycle, who, level) for who in
    mdc, host (the host's MDIO driver), other (the second module) and keyer
    (the judge's model of the module, used only by the self-checks), and the
    cycle of every MDC rising edge."""

    def __init__(self, frames, gaps_us, clk_hz, f_mdc=F_MDC):
        self.clk_hz = clk_hz
        per = int(round(clk_hz / f_mdc))
        half = per // 2
        ns = lambda t: int(round(t * clk_hz / 1e9))
        self.period = per
        ev = []
        self.rises = []
        t = ns(START_NS)
        for f, gap in zip(frames, gaps_us):
            t += ns(gap * 1000)
            bits = frame_bits(f)
            reading = f.op in (OP_READINC, OP_READ)
            rise = [t + i * per + half for i in range(64)]
            self.rises += rise
            for i, b in enumerate(bits):
                if reading and i >= 46:
                    break
                ev.append((t + i * per, "host", b))
                ev.append((rise[i], "mdc", 1))
                ev.append((t + (i + 1) * per, "mdc", 0))
            if reading:
                ev.append((t + 46 * per, "host", 1))            # host releases for TA
                for i in range(46, 64):
                    ev.append((rise[i], "mdc", 1))
                    ev.append((t + (i + 1) * per, "mdc", 0))
                who = f.src
                dly = ns(T_VAL_NS if who == "keyer" else OTHER_DLY_NS)   # the model module at the limit
                ev.append((rise[46] + dly, who, 0))             # TA bit 2
                for i in range(16):
                    ev.append((rise[47 + i] + dly, who, bits[48 + i]))
                ev.append((rise[63] + dly, who, 1))             # release after D0
            t += 64 * per
            ev.append((t, "host", 1))
        self.t_last = t
        self.t_end = t + ns(TAIL_NS)
        order = {"host": 0, "other": 1, "keyer": 2, "mdc": 3}
        self.events = sorted(ev, key=lambda e: (e[0], order[e[1]]))

    def edges(self, with_keyer=True):
        """{mdc: edges, mdio: edges} of the whole bus (the pad levels)."""
        lv = {"mdc": 0, "host": 1, "other": 1, "keyer": 1}
        out = {"mdc": [(0, 0)], "mdio": [(0, 1)]}
        ev = [e for e in self.events if with_keyer or e[1] != "keyer"]
        for i, (c, who, v) in enumerate(ev):
            lv[who] = v
            if i + 1 < len(ev) and ev[i + 1][0] == c:
                continue                     # settle every change of one cycle first
            for name, val in (("mdc", lv["mdc"]), ("mdio", lv["host"] & lv["other"] & lv["keyer"])):
                if out[name][-1][1] != val:
                    out[name].append((c, val))
        return out

    def keyer_changes(self):
        """The judge's model of the module as a drive record: [(cycle, state)]
        with state "Z" (released) or 0 (driving low), from cycle 0."""
        out = [(0, "Z")]
        for c, who, v in self.events:
            if who == "keyer":
                s = "Z" if v else 0
                if out[-1][1] != s:
                    out.append((c, s))
        return out

    def model(self):
        """The host and the second module as a Rig model (rig.cycle,
        rig.set_ext only)."""
        ev = [e for e in self.events if e[1] != "keyer"]
        st = {"i": 0, "host": 1, "other": 1}

        def run(rig):
            i = st["i"]
            changed = False
            while i < len(ev) and ev[i][0] <= rig.cycle:
                _, who, v = ev[i]
                if who == "mdc":
                    rig.set_ext(MDC, v)
                else:
                    st[who] = v
                    changed = True
                i += 1
            if changed:
                rig.set_ext(MDIO, st["host"] & st["other"])
            st["i"] = i
        return run


# ---------------------------------------------------------------- expectations

def cfp_tables():
    """From the pinned cfp decoder: the address ranges with their long
    names, and the module identifier names."""
    src = pj.decoder_source("cfp", "pd.py")
    ranges = [(int(a, 16), int(b, 16), name) for a, b, name in re.findall(
        r"range\(0x([0-9A-Fa-f]+), 0x([0-9A-Fa-f]+) \+ 1\):\s*\n\s*self\.putx\(\[0, \['([^']*)'", src)]
    ids = {int(k, 16): v for k, v in re.findall(r"\n\s*0x([0-9A-Fa-f]+): '([^']*)',", src)}
    assert len(ranges) == 10 and ids.get(0x0E) == "CFP", "the pinned cfp decoder changed"
    return ranges, ids


def expected_decode(frames):
    """What the pinned decoders show, from their own rules: mdio's Decode
    row (one text per write or read frame, with mdio's single address
    register, incremented after a post-read-increment read) and cfp's two
    rows (one region per read in a known range; the module identifier for a
    read at 8000h)."""
    ranges, ids = cfp_tables()
    addr = -1
    mdio, regs, decs = [], [], []
    for f in frames:
        if f.op == OP_ADDR:
            addr = f.data
            continue
        rd = f.op in (OP_READINC, OP_READ)
        t = ("ADDR: %04X " % addr) if addr != -1 else "ADDR: UKWN "
        t += ("READ:  %04X" if rd else "WRITE: %04X") % f.data
        mdio.append(t + " PRTAD: %02d DEVAD: %02d" % (f.port, f.dev))
        if rd:
            for a, b, name in ranges:
                if a <= addr <= b:
                    regs.append(name)
            if addr == 0x8000:
                decs.append("Module identifier: %s" % ids.get(f.data, "Reserved"))
            if f.op == OP_READINC and addr != -1:
                addr += 1
    return mdio, regs, decs


def decoded(vcd):
    """(mdio decode texts, cfp register texts, cfp decode texts, problems)."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if a.row == "Frame errors" or "ERROR" in a.text
                or "rror" in a.row or "arning" in a.row]
    mdio = [a.text for a in anns if a.pd.startswith("mdio") and a.row == "Decode"]
    regs = [a.text for a in anns if a.pd.startswith("cfp") and a.row == "Registers"]
    decs = [a.text for a in anns if a.pd.startswith("cfp") and a.row == "Decodes"]
    return mdio, regs, decs, problems


def check_decode(vcd, frames):
    mdio, regs, decs, problems = decoded(vcd)
    want = expected_decode(frames)
    assert not problems, "error annotations: %s" % (problems[:5],)
    for name, got, exp in (("mdio Decode", mdio, want[0]), ("cfp Registers", regs, want[1]),
                           ("cfp Decodes", decs, want[2])):
        assert got == exp, "%s row:\n  sent %s\n  read %s" % (name, exp, got)


def timing_problems(mdc_edges, changes, frames, clk_hz):
    """Every change of the module's drive (`changes`, [(cycle, state)] from
    cycle 0) lies within T_VAL_NS after an MDC rising edge of bits 46 to 63
    of a read frame addressed to it (KT38.12, KT38.14), and the module is
    released T_VAL_NS after the rising edge of each such frame's bit 63. A
    change before the first MDC rising edge has no edge to count from and
    is a fault (reset is not an edge)."""
    lim = int(T_VAL_NS * clk_hz // 1e9)
    rises = [c for c, v in mdc_edges[1:] if v == 1]
    out = []
    if len(rises) != 64 * len(frames):
        return ["%d MDC rising edges for %d frames" % (len(rises), len(frames))]
    import bisect
    for c, s in changes[1:]:
        k = bisect.bisect_right(rises, c) - 1
        if k < 0:
            out.append("cycle %d: MDIO %s before the first MDC rising edge" % (c, s))
            continue
        f, b = divmod(k, 64)
        if frames[f].src != "keyer" or not 46 <= b <= 63:
            out.append("cycle %d: MDIO %s after bit %d of frame %d (%s), outside the module's "
                       "read window" % (c, s, b, f, frames[f]))
        elif c - rises[k] > lim:
            out.append("cycle %d: MDIO %s %d cycles after the rising edge of bit %d of frame %d "
                       "(limit %d)" % (c, s, c - rises[k], b, f, lim))
    for f, fr in enumerate(frames):
        if fr.src != "keyer":
            continue
        t = rises[64 * f + 63] + lim
        state = [s for c, s in changes if c <= t][-1]
        if state != "Z":
            out.append("frame %d: MDIO still driven %d cycles after the rising edge of D0"
                       % (f, lim))
    return out


# ---------------------------------------------------------------- running

def drive_recorder(rig):
    """A Rig model recording the core's own drive of MDIO: "Z" (uio_oe
    clear), else the level it drives. Used by the timing test only."""
    rec = [(0, "Z")]

    def run(r):
        m = r.m
        s = (m.uio_out >> MDIO) & 1 if (m.uio_oe >> MDIO) & 1 else "Z"
        if s != rec[-1][1]:
            rec.append((r.cycle, s))
    rig.add(run)
    return rec


def run_fw(clk_hz, path=None, seed=38, record=False):
    prtad, frames, gaps = script(seed)
    sch = Schedule(frames, gaps, clk_hz)
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    rig.send(host_bytes(prtad, frames))
    rig.add(sch.model())
    rec = drive_recorder(rig) if record else None
    rig.run(cycles=sch.t_end)
    return rig, prtad, frames, sch, rec


def need_fw():
    if not os.path.exists(pj.fw_path(FW)):
        pytest.fail("%s does not exist yet: the firmware under test is missing" % pj.fw_path(FW))


def _fits(clk_hz):
    need_fw()
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256, "%d words" % words
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if re.search(r"\b(LATE|UNBOUNDED|LIMIT)\b", ln)]
    assert not bad, "check-timing lines the CI refuses (even waived): %s" % bad


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_cfp_fits(clk_hz):
    _fits(clk_hz)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_cfp_decodes(clk_hz, tmp_path):
    need_fw()
    rig, prtad, frames, _, _ = run_fw(clk_hz)
    check_decode(rig.vcd(tmp_path / "cfp.vcd", PINS), frames)
    want = expected_outbox(prtad, frames)
    got = rig.out[0]
    assert got == want, "outbox: expected %s, got %s" % (bytes(want).hex(" "), bytes(got).hex(" "))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_cfp_timing(clk_hz):
    need_fw()
    rig, prtad, frames, _, rec = run_fw(clk_hz, record=True)
    bad = timing_problems(rig.edges(MDC), rec, frames, clk_hz)
    assert not bad, "\n".join(bad[:10])


def _broken_copy(edges, sch, frames, clk_hz):
    """MDIO inverted over data bit D7 of the first read the module answers,
    from just after its rising edge to just after the next one."""
    f = next(i for i, fr in enumerate(frames) if fr.src == "keyer")
    k = 64 * f + 56                      # bit 56 is D7
    r0, r1 = sch.rises[k - 1], sch.rises[k]
    d = int(T_VAL_NS * clk_hz // 1e9) + 2
    return pj.invert(edges, r0 + d, r1 + d)


@pj.need_sigrok()
def test_cfp_broken(tmp_path):
    need_fw()
    clk = pj.CLOCKS[0]
    rig, prtad, frames, sch, _ = run_fw(clk)
    broken = _broken_copy(rig.edges(MDIO), sch, frames, clk)
    vcd = rig.vcd(tmp_path / "b.vcd", PINS, edges={"mdio": broken})
    with pytest.raises(AssertionError):
        check_decode(vcd, frames)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_cfp_selfcheck_model(clk_hz, tmp_path):
    prtad, frames, gaps = script()
    sch = Schedule(frames, gaps, clk_hz)
    e = sch.edges()
    check_decode(pj.write_vcd(tmp_path / "m.vcd", clk_hz, e, sch.t_end), frames)
    assert not timing_problems(e["mdc"], sch.keyer_changes(), frames, clk_hz)
    broken = _broken_copy(e["mdio"], sch, frames, clk_hz)
    vcd = pj.write_vcd(tmp_path / "mb.vcd", clk_hz, {"mdc": e["mdc"], "mdio": broken}, sch.t_end)
    with pytest.raises(AssertionError):
        check_decode(vcd, frames)
    # a module that answers late, or drives outside its read windows, fails timing
    late = [(c + (int(T_VAL_NS * clk_hz // 1e9) + 1 if c else 0), s) for c, s in sch.keyer_changes()]
    assert timing_problems(e["mdc"], late, frames, clk_hz)
    assert timing_problems(e["mdc"], [(0, "Z"), (5, 0), (6, "Z")], frames, clk_hz)
    # without the module, the reads addressed to it fail the decode
    alone = sch.edges(with_keyer=False)
    with pytest.raises(AssertionError):
        check_decode(pj.write_vcd(tmp_path / "ma.vcd", clk_hz, alone, sch.t_end), frames)
    # rtl_case's exchange at MDC 250 kHz
    _, sframes, sgaps = short_script()
    ss = Schedule(sframes, sgaps, clk_hz, F_MDC_SHORT)
    check_decode(pj.write_vcd(tmp_path / "ms.vcd", clk_hz, ss.edges(), ss.t_end), sframes)
    assert not timing_problems(ss.edges()["mdc"], ss.keyer_changes(), sframes, clk_hz)


@pj.need_sigrok()
def test_cfp_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, prtad, frames, _, _ = run_fw(pj.CLOCKS[0], str(null))
    with pytest.raises(AssertionError):
        check_decode(rig.vcd(tmp_path / "n.vcd", PINS), frames)
    assert rig.out[0] != expected_outbox(prtad, frames)


# ---------------------------------------------------------------- RTL and bench

def short_script():
    """rtl_case's message: port 5; address 8000h, read the module
    identifier with post-read increment (CFP), read 8001h."""
    prtad = 5
    frames = [Frame(prtad, DEVAD, OP_ADDR, 0x8000, "host"),
              Frame(prtad, DEVAD, OP_READINC, 0x000E, "keyer"),
              Frame(prtad, DEVAD, OP_READ, 0x0042, "keyer")]
    return prtad, frames, [0, 0, 0]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py): one short exchange at MDC 250 kHz. `check`
    reads only the recording (edges, vcd), rig.ns, rig.cycles and
    rig.clk_hz."""
    clk = int(clk_hz)
    prtad, frames, gaps = short_script()
    sch = Schedule(frames, gaps, clk, F_MDC_SHORT)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            check_decode(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), frames)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=host_bytes(prtad, frames),
                models=[sch.model()], cycles=sch.t_end, pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_cfp_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    need_fw()
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
