"""Judge T2-29, avr_isp: Keyer is the target AVR of In-System Programming.

The judge plays the programmer (SPI master, mode 0) on three inputs: SCK,
MOSI and RESET. The firmware answers on MISO the way an AVR does in serial
programming mode: every byte it shifts out is the byte it received in the
byte before (AVR910 3.1), except byte 4 of a read instruction, which is the
answer the host queued in thread 0's inbox. While RESET is high the target
is not in programming mode and ignores SCK; every RESET fall starts a new
session at a byte boundary.

The recording (SCK, MOSI, RESET, MISO) is decoded by sigrok's `spi` with
RESET as its active-low CS#, stacked with `avr_isp`. Checked: the
`avr_isp` command and device annotations equal what the judge's programmer
sent and the host queued; no layer shows a warning; the MISO byte stream
equals the shift-register echo (every byte from the second of a session);
MISO changes only in the microsecond after an SCK fall (timing).

Facts: facts.md rows KT29.*; the sheet: TASK.md.
"""

import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "avr_isp.s"

SCK, MOSI, RESET = 8 + 3, 8 + 4, 8 + 5     # ui3, ui4, ui5 (pins 11, 12, 13): the programmer
MISO = 16 + 5                              # uo5 (pin 21): the firmware
PINS = {"sck": SCK, "mosi": MOSI, "reset": RESET, "miso": MISO}

# The judge's programmer, in ns (TASK.md "Wire timing").
T_PHASE = 4000           # each SCK high and low phase within a byte: 125 kHz
T_BYTE_GAP = (0, 12000)  # extra SCK-low time between the bytes of an instruction
T_INSN_GAP = (20000, 60000)   # extra SCK-low time between instructions
T_LEAD = 20000           # RESET low (or power-up) to the first SCK rise
T_TAIL = 10000           # the last SCK fall of a session to RESET rising
T_RESET_HIGH = 60000     # RESET high between sessions
T_STRAY = 8000           # RESET rise to the first stray pulse's MOSI (its SCK rise 4 us later); last stray fall to RESET fall, at least
T_MISO = 1000            # MISO settles within this after an SCK fall (KT29.9, relaxed)
T_END = 20000            # the recording runs on after the last RESET rise

READS = (0x20, 0x28, 0x30, 0x50, 0x58, 0xA0)   # byte 1 of the read instructions (KT29.5)

STACK = ["spi:clk=sck:miso=miso:mosi=mosi:cs=reset:cs_polarity=active-low:cpol=0:cpha=0"
         ":bitorder=msb-first:wordsize=8", "avr_isp"]
ANN = "spi=miso-data-vals:mosi-data-vals:other,avr_isp"


# ---------------------------------------------------------------- the content

def part_table():
    """{(family, number): name} from the pinned decoder's parts.py, without
    the two entries that are not parts (erased, locked)."""
    src = pj.decoder_source("avr_isp", "parts.py")
    out = {}
    for fam, num, name in re.findall(r"\(0x([0-9A-Fa-f]{2}), 0x([0-9A-Fa-f]{2})\): '([^']*)'", src):
        if not name.startswith("Device"):
            out[(int(fam, 16), int(num, 16))] = name
    return out


FALLBACK_PARTS = {(0x93, 0x0B): "ATtiny85", (0x95, 0x0F): "ATmega328P"}   # KT29.6, KT29.7


def session(rng, parts, n_extra, erase):
    """One programming session: [(4 command bytes, answer or None)]. Programming
    Enable, the three signature bytes in order, n_extra random instructions,
    and a Chip Erase last when `erase` (the only way to end an erase is to
    release RESET, KT29.12)."""
    def dc():
        return rng.randrange(256)                # a byte the target does not use
    fam, num = rng.choice(sorted(parts))
    out = [([0xAC, 0x53, 0x00, 0x00], None),
           ([0x30, 0x00, 0x00, dc()], 0x1E),
           ([0x30, 0x00, 0x01, dc()], fam),
           ([0x30, 0x00, 0x02, dc()], num)]
    for _ in range(n_extra):
        k = rng.randrange(9)
        if k == 0:
            out.append(([0x50, 0x00, 0x00, dc()], dc()))          # fuse low
        elif k == 1:
            out.append(([0x58, 0x08, 0x00, dc()], dc()))          # fuse high
        elif k == 2:
            out.append(([0x50, 0x08, 0x00, dc()], dc()))          # extended fuse
        elif k == 3:
            out.append(([0x58, 0x00, 0x00, dc()], dc()))          # lock bits
        elif k == 4:
            a = rng.randrange(0x200)
            out.append(([0xA0, a >> 8, a & 0xFF, dc()], dc()))    # EEPROM
        elif k == 5:
            a = rng.randrange(0x1000)
            out.append(([rng.choice((0x20, 0x28)), a >> 8, a & 0xFF, dc()], dc()))  # flash
        elif k in (6, 7):
            out.append(([rng.choice((0x40, 0x48)), 0x00, rng.randrange(32), dc()], None))  # load page
        else:
            a = rng.randrange(0x1000) & ~0x1F
            out.append(([0x4C, a >> 8, a & 0xFF, 0x00], None))    # write page
    if erase:
        out.append(([0xAC, 0x80, 0x00, 0x00], None))
    return out


def messages(parts, seed=29, n=3):
    rng = random.Random(seed)
    return [session(rng, parts, rng.randrange(3, 8), i % 2 == 0) for i in range(n)]


def answers(sessions):
    """The bytes the host queues: every read instruction's answer, in order."""
    return [a for s in sessions for _, a in s if a is not None]


def expected(sessions, parts_all):
    """(commands, devices): the `avr_isp` texts the sessions must decode to,
    in the decoder's own words (the pinned pd.py's formats)."""
    cmds, devs = [], []
    fam = None
    for s in sessions:
        for c, a in s:
            if c[:2] == [0xAC, 0x53]:
                cmds.append("Programming enable")
            elif c[0] == 0xAC:
                cmds.append("Chip erase")
            elif c[:3] == [0x50, 0x00, 0x00]:
                cmds.append("Read fuse bits: 0x%02x" % a)
            elif c[:3] == [0x58, 0x08, 0x00]:
                cmds.append("Read fuse high bits: 0x%02x" % a)
            elif c[:3] == [0x50, 0x08, 0x00]:
                cmds.append("Read extended fuse bits: 0x%02x" % a)
            elif c[0] == 0x30 and c[2] == 0:
                cmds.append("Vendor code: 0x%02x (Atmel)" % a)
            elif c[0] == 0x30 and c[2] == 1:
                cmds.append("Part family / memory size: 0x%02x" % a)
                fam = a
            elif c[0] == 0x30 and c[2] == 2:
                cmds.append("Part number: 0x%02x" % a)
                if (fam, a) in parts_all:
                    devs.append("Device: Atmel %s" % parts_all[(fam, a)])
            elif c[:2] == [0x58, 0x00]:
                cmds.append("Read lock bits: 0x%02x" % a)
            elif c[0] == 0xA0:
                cmds.append("Read EEPROM Memory: [0x%03x]: 0x%02x" % (((c[1] & 1) << 8) + c[2], a))
            elif c[0] in (0x20, 0x28):
                cmds.append("Read program memory %s: [0x%03x]: 0x%02x"
                            % ("High" if c[0] & 8 else "Low", ((c[1] & 0x0F) << 8) + c[2], a))
            elif c[0] in (0x40, 0x48):
                cmds.append("Load program memory page %s: [0x%03x]: 0x%02x"
                            % ("High" if c[0] & 8 else "Low", c[2] & 0x1F, c[3]))
            elif c[0] == 0x4C:
                cmds.append("Write program memory page: 0x%02x" % (((c[1] & 0x0F) << 3) + (c[2] << 5)))
            else:
                raise AssertionError("the judge sends no %r" % c)
    return cmds, devs


def miso_bytes(sessions):
    """Per session, the bytes MISO must carry (None: the first byte of a
    session, which is free). AVR910 3.1: each byte returned is the byte just
    received, except a read's byte 4, the answer."""
    out = []
    for s in sessions:
        mosi = [b for c, _ in s for b in c]
        exp = [None]
        for i in range(1, len(mosi)):
            c, a = s[i // 4]
            exp.append(a if (i % 4 == 3 and a is not None) else mosi[i - 1])
        out.append(exp)
    return out


# ---------------------------------------------------------------- the programmer

def programmer(sessions, seed=1):
    """The judge's programmer as ns events: ({pin: [(t_ns, level)]}, t_end_ns,
    bytes), where bytes is [(session, [8 rise times], [8 fall times])]."""
    rng = random.Random(seed)
    ev = {"sck": [(0, 0)], "mosi": [(0, 0)], "reset": [(0, 0)]}   # power-up: RESET and SCK low (KT29.2)
    nbytes = []
    t = 0
    for si, s in enumerate(sessions):
        if si:
            ev["reset"].append((t, 1))            # a positive RESET pulse with stray SCK pulses
            t += T_STRAY
            for _ in range(rng.randrange(1, 8)):
                ev["mosi"].append((t, rng.randrange(2)))
                ev["sck"].append((t + T_PHASE, 1))
                ev["sck"].append((t + 2 * T_PHASE, 0))
                t += 2 * T_PHASE
            t = max(t + T_STRAY, ev["reset"][-1][0] + T_RESET_HIGH)
            ev["reset"].append((t, 0))
        t += T_LEAD - T_PHASE
        for k, (c, _) in enumerate(s):
            if k:
                t += rng.randrange(*T_INSN_GAP)
            for j, b in enumerate(c):
                if j:
                    t += rng.randrange(*T_BYTE_GAP)
                rises, falls = [], []
                for i in range(8):
                    ev["mosi"].append((t, (b >> (7 - i)) & 1))     # set 4 us before the rise
                    rises.append(t + T_PHASE)
                    falls.append(t + 2 * T_PHASE)
                    ev["sck"].append((t + T_PHASE, 1))
                    ev["sck"].append((t + 2 * T_PHASE, 0))
                    t += 2 * T_PHASE
                nbytes.append((si, rises, falls))
        t += T_TAIL
    ev["reset"].append((t, 1))
    t += T_END
    for k in ev:
        ev[k] = _squash(ev[k])
    return ev, t, nbytes


def _squash(e):
    out = []
    for c, v in sorted(e, key=lambda x: x[0]):
        if out and out[-1][0] == c:
            out[-1] = (c, v)
        elif not out or out[-1][1] != v:
            out.append((c, v))
    if out and out[0][0] != 0:
        out.insert(0, (0, 0))
    out2 = []
    for c, v in out:
        if not out2 or out2[-1][1] != v:
            out2.append((c, v))
    return out2


def cyc(t_ns, clk_hz):
    return int(round(t_ns * clk_hz / 1e9))


def line_model(ev, clk_hz):
    """A Rig model that plays the programmer's events on the ui pins."""
    sched = sorted((cyc(t, clk_hz), PINS[n], v) for n, e in ev.items() for t, v in e)
    state = {"i": 0}

    def model(rig):
        i = state["i"]
        while i < len(sched) and sched[i][0] <= rig.cycle:
            rig.set_ext(sched[i][1], sched[i][2])
            i += 1
        state["i"] = i
    return model


def target_model(ev, queued, clk_hz, delay_ns=200, obey_reset=True):
    """The judge's own target, bit by bit on the programmer's events: an
    8-bit shift register (AVR910 3.1) that takes MOSI on each SCK rise and
    puts the next MISO bit out delay_ns after each SCK fall; byte 4 of a
    read instruction is the next queued answer. While RESET is high it
    ignores SCK, and a RESET fall restarts it at a byte boundary with 0 to
    send. obey_reset=False is a broken target that counts every SCK pulse.
    Returns MISO's edges in cycles."""
    q = list(queued)
    evs = sorted((t, n, v) for n in ("sck", "reset") for t, v in ev[n] if t > 0)

    def level(name, t):
        v = 0
        for tt, vv in ev[name]:
            if tt > t:
                break
            v = vv
        return v

    out = [(0, 0)]
    rx = nbits = send = 0
    insn = []

    def put(t, v):
        if out[-1][1] != v:
            out.append((cyc(t, clk_hz), v))

    for t, n, v in evs:
        if n == "reset":
            if v == 0 and obey_reset:
                rx = nbits = send = 0
                insn = []
                put(t + delay_ns, 0)
            continue
        if obey_reset and level("reset", t):
            continue
        if v == 1:
            rx = ((rx << 1) | level("mosi", t)) & 0xFF
            nbits += 1
            if nbits == 8:
                insn.append(rx)
                send = q.pop(0) if (len(insn) == 3 and insn[0] in READS) else rx
                nbits = 0
                if len(insn) == 4:
                    insn = []
        else:
            put(t + delay_ns, (send >> (7 - nbits)) & 1)
    return out


def ns_edges(ev, clk_hz):
    return {n: [(cyc(t, clk_hz), v) for t, v in e] for n, e in ev.items()}


# ---------------------------------------------------------------- judging

def decoded(vcd):
    """(commands, devices, miso bytes, problems) as sigrok reads the recording.
    A decoder that fails (a vendor code its table lacks) is a problem."""
    try:
        anns = pj.decode(vcd, STACK, ann=ANN)
    except pj.SigrokError as e:
        return [], [], [], ["sigrok failed: %s" % str(e)[-400:]]
    problems = [a for a in anns if "arning" in a.row or "arning" in a.text or "rror" in a.text
                or a.row == "Other" or "nknown" in a.text]
    cmds = [a.text for a in anns if a.pd.startswith("avr_isp") and a.row == "Commands"]
    devs = [a.text for a in anns if a.pd.startswith("avr_isp") and a.row == "Devices"]
    miso = [int(a.text, 16) for a in anns if a.pd.startswith("spi") and a.row == "MISO data"]
    return cmds, devs, miso, problems


def judge(vcd, sessions, parts_all):
    """A list of failures (empty: the recording decodes to the sessions)."""
    cmds, devs, miso, problems = decoded(vcd)
    fails = []
    if problems:
        fails.append("warnings or errors: %s" % [getattr(p, "text", p) for p in problems[:5]])
    ecmds, edevs = expected(sessions, parts_all)
    if cmds != ecmds:
        bad = next((i for i, (a, b) in enumerate(zip(cmds, ecmds)) if a != b), min(len(cmds), len(ecmds)))
        fails.append("avr_isp read %d commands for %d; first difference at %d: read %r, sent %r"
                     % (len(cmds), len(ecmds), bad, cmds[bad] if bad < len(cmds) else None,
                        ecmds[bad] if bad < len(ecmds) else None))
    if devs != edevs:
        fails.append("devices: read %r, expected %r" % (devs, edevs))
    flat = [b for s in miso_bytes(sessions) for b in s]
    if len(miso) != len(flat):
        fails.append("spi read %d MISO bytes for %d" % (len(miso), len(flat)))
    else:
        for i, (g, e) in enumerate(zip(miso, flat)):
            if e is not None and g != e:
                fails.append("MISO byte %d is 0x%02x, the target must return 0x%02x" % (i, g, e))
                break
    return fails


def timing_problems(edges, clk_hz):
    """MISO may change only while RESET is low after the session's first SCK
    rise if it is within T_MISO after an SCK fall, with SCK still low.
    edges: {name: [(cycle, level)]}. Returns a list of failures."""
    w = cyc(T_MISO, clk_hz)
    sck, rst = edges["sck"], edges["reset"]
    out = []

    def last(e, c):
        """The last edge of e at or before cycle c: (cycle, level)."""
        best = e[0]
        for x in e:
            if x[0] > c:
                break
            best = x
        return best

    for c, v in edges["miso"][1:]:
        rc, rv = last(rst, c)
        if rv != 0:
            continue                                   # RESET high: not in programming mode
        if not any(rc < sc <= c and sv == 1 for sc, sv in sck):
            continue                                   # before the session's first SCK rise
        sc, sv = last(sck, c)
        if sv != 0 or c - sc > w:
            out.append("MISO changed at cycle %d, %d cycles after the last SCK %s at %d (limit: %d cycles "
                       "after a fall)" % (c, c - sc, "fall" if sv == 0 else "rise", sc, w))
    return out


# ---------------------------------------------------------------- running

def fw_file():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "%s does not exist: the firmware for T2-29 avr_isp is not written yet" % path
    return path


def run_fw(clk_hz, sessions, path=None):
    ev, t_end, _ = programmer(sessions)
    rig = pj.Rig(path or fw_file(), clk_hz)
    rig.send(answers(sessions))
    rig.add(line_model(ev, clk_hz))
    rig.run(cycles=cyc(t_end, clk_hz))
    return rig


@pytest.fixture(scope="module")
def parts():
    return part_table()


@pytest.mark.parametrize("clk_hz", [None] + list(pj.CLOCKS))
def test_avr_isp_fits(clk_hz):
    path = fw_file()
    if clk_hz is not None:
        _, _, words = pj.assemble(path, clk_hz)
        assert words <= 256, "%d words" % words
        ok, report = pj.check_timing(path, clk_hz)
    else:
        import subprocess
        p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                           capture_output=True, text=True, timeout=120)
        ok, report = p.returncode == 0, (p.stdout + p.stderr).strip()
    assert ok, report
    bad = [ln for ln in report.splitlines() if re.match(r"\s*(LATE|UNBOUNDED|LIMIT)\b", ln)]
    assert not bad, "the repository's CI refuses these, waived or not:\n" + "\n".join(bad)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_avr_isp_decodes(clk_hz, tmp_path, parts):
    sessions = messages(parts)
    rig = run_fw(clk_hz, sessions)
    fails = judge(rig.vcd(tmp_path / "isp.vcd", PINS), sessions, part_table_all())
    assert not fails, "\n".join(fails)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_avr_isp_timing(clk_hz):
    """KT29.4, KT29.9: the target shifts MISO out on the SCK fall; the judge
    allows T_MISO after the fall, and no change while SCK is high."""
    sessions = messages(FALLBACK_PARTS)
    clk = clk_hz
    rig = run_fw(clk, sessions)
    edges = {n: rig.edges(p) for n, p in PINS.items()}
    fails = timing_problems(edges, clk)
    assert not fails, "\n".join(fails[:10])
    assert len(edges["miso"]) > 1, "MISO never changed"


@pj.need_sigrok()
def test_avr_isp_broken(tmp_path, parts):
    sessions = messages(parts)
    clk = pj.CLOCKS[0]
    rig = run_fw(clk, sessions)
    _, _, nbytes = programmer(sessions)
    _, rises, _ = nbytes[11]                  # byte 4 of the first part-family read: its answer
    e = rig.edges(MISO)
    c0, c1 = cyc(rises[2] - T_PHASE, clk), cyc(rises[2] + T_PHASE, clk)    # bit 5
    broken = pj.invert(e, c0, c1)
    fails = judge(rig.vcd(tmp_path / "b.vcd", PINS, edges={"miso": broken}), sessions, part_table_all())
    assert fails, "a MISO bit inverted in the part-family byte still decoded as sent"


def part_table_all():
    """The decoder's whole part table (devices the decoder names)."""
    src = pj.decoder_source("avr_isp", "parts.py")
    return {(int(f, 16), int(n, 16)): name for f, n, name in
            re.findall(r"\(0x([0-9A-Fa-f]{2}), 0x([0-9A-Fa-f]{2})\): '([^']*)'", src)}


def model_recording(sessions, clk):
    ev, t_end, nbytes = programmer(sessions)
    edges = ns_edges(ev, clk)
    edges["miso"] = target_model(ev, answers(sessions), clk)
    return edges, cyc(t_end, clk), nbytes


@pj.need_sigrok()
def test_avr_isp_selfcheck_model(tmp_path, parts):
    sessions = messages(parts)
    for clk in pj.CLOCKS:
        edges, t_end, nbytes = model_recording(sessions, clk)
        assert not timing_problems(edges, clk)
        fails = judge(pj.write_vcd(tmp_path / "m.vcd", clk, edges, t_end), sessions, part_table_all())
        assert not fails, "\n".join(fails)
    _, rises, _ = nbytes[11]
    bad = dict(edges, miso=pj.invert(edges["miso"], cyc(rises[2] - T_PHASE, clk), cyc(rises[2] + T_PHASE, clk)))
    assert judge(pj.write_vcd(tmp_path / "mb.vcd", clk, bad, t_end), sessions, part_table_all())
    # a target that never drives MISO
    flat = dict(edges, miso=[(0, 0)])
    assert judge(pj.write_vcd(tmp_path / "mz.vcd", clk, flat, t_end), sessions, part_table_all())
    # a target that counts the SCK pulses sent while RESET is high
    ev, _, _ = programmer(sessions)
    deaf = target_model(ev, answers(sessions), clk, obey_reset=False)
    assert judge(pj.write_vcd(tmp_path / "md.vcd", clk, dict(edges, miso=deaf), t_end), sessions,
                 part_table_all())
    # a target that sets MISO 3 us after the fall still decodes but fails the timing check
    late = target_model(ev, answers(sessions), clk, delay_ns=3000)
    assert not judge(pj.write_vcd(tmp_path / "ml.vcd", clk, dict(edges, miso=late), t_end), sessions,
                     part_table_all())
    assert timing_problems(dict(edges, miso=late), clk)


@pj.need_sigrok()
def test_avr_isp_selfcheck_null(tmp_path, parts):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    sessions = messages(parts)
    rig = run_fw(pj.CLOCKS[0], sessions, str(null))
    assert judge(rig.vcd(tmp_path / "n.vcd", PINS), sessions, part_table_all())


# ---------------------------------------------------------------- RTL and bench

def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run and the bench run: one short session (Programming
    Enable, the ATtiny85's signature, the high byte of flash word 0x104 as in
    AVR910 table 3-5), ended by RESET rising. About 95,000 cycles at 60 MHz."""
    clk = clk_hz
    sessions = [[([0xAC, 0x53, 0x00, 0x00], None),
                 ([0x30, 0x00, 0x00, 0x5A], 0x1E),
                 ([0x30, 0x00, 0x01, 0xA5], 0x93),
                 ([0x30, 0x00, 0x02, 0x3C], 0x0B),
                 ([0x28, 0x01, 0x04, 0xC3], 0x0F)]]
    ev, t_end, _ = programmer(sessions)
    parts_all = {(0x93, 0x0B): "ATtiny85"}

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            fails = judge(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), sessions, parts_all)
        assert not fails, "\n".join(fails)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=answers(sessions), models=[line_model(ev, clk)],
                cycles=cyc(t_end, clk), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_avr_isp_rtl_case():
    case = rtl_case()
    rig = pj.Rig(fw_file(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
