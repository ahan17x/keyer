"""Judge for T2-30, `arm_tpiu` (catalogue tier 2): Keyer as the target's
Trace Port Interface Unit with the formatter on, sending Serial Wire Output
in UART (NRZ) mode. Host records (source ID, data bytes) are wrapped in
CoreSight formatter frames (16 bytes: IDs and data in bytes 0 to 14, the
auxiliary bits in byte 15) behind a full frame sync (FF FF FF 7F), and each
trace is flushed by completing its last frame with the null ID.

sigrok decodes the line with `uart` and `arm_tpiu` stacked; `arm_tpiu`
shows one source's data per instance (option `stream`), so the judge runs
the stack once per source ID and merges the data annotations by time.
Facts (KT30.n) are in facts.md; TASK.md is the writer's sheet.
"""

import math
import os
import random
import re
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "arm_tpiu.s"
SWO = 21                     # uo5: TRACESWO
PINS = {"swo": SWO}
BAUD = 115200                # KT30.13: any integer divisor of the reference clock
RTL_CLK_HZ = 30_000_000      # nightly RTL run: 260 cycles a bit, same 115200 baud (F-005)
SYNC = [0xFF, 0xFF, 0xFF, 0x7F]   # KT30.6: 0x7FFFFFFF, least significant byte first
LEAD_BITS = 2                # idle high before the first start bit
MAX_IDLE_BITS = 4            # idle between two bytes of one frame (decoder resets past 6)


def div(clk_hz):
    return round(clk_hz / BAUD)


# ---------------------------------------------------------------- content

def make_traces(seed):
    rng = random.Random(seed)
    ids = rng.sample(range(0x01, 0x70), 3)
    traces = []
    for nrec in (6, 4):
        traces.append([(rng.choice(ids), bytes(rng.randrange(256) for _ in range(rng.randrange(1, 9))))
                       for _ in range(nrec)])
    return traces


def host_bytes(traces):
    """Inbox bytes: per record its ID, its length and its data; 0x00 after each trace."""
    out = []
    for tr in traces:
        for sid, data in tr:
            out += [sid, len(data)] + list(data)
        out.append(0x00)
    return out


def expected(traces):
    """[(source id, byte)] in the order the host sent them."""
    return [(sid, b) for tr in traces for sid, data in tr for b in data]


def format_trace(records):
    """The judge's own formatter (KT30.1 to KT30.4, KT30.9): frames of 16
    bytes. The ID is stated at the start of the trace; an ID change that
    falls on an odd byte uses the delayed form (aux bit 1); the trace is
    flushed by completing the frame with the null ID."""
    toks, cur = [], None
    for sid, data in records:
        if sid != cur:
            toks.append(("id", sid))
            cur = sid
        toks += [("d", b) for b in data]
    frames, i, n = [], 0, len(toks)
    while i < n:
        fr, aux, s, done = [0] * 16, 0, 0, False
        while s < 15 and not done:
            if s % 2:
                fr[s] = toks[i][1]
                i, s = i + 1, s + 1
                continue
            t = toks[i] if i < n else None
            if t is None:
                fr[s], done = 0x01, True                     # null ID, rest 0x00
            elif t[0] == "id":
                fr[s] = (t[1] << 1) | 1
                i, s = i + 1, s + 1
            else:
                nxt = toks[i + 1] if i + 1 < n else None
                if s < 14 and (nxt is None or nxt[0] == "id"):
                    nid = nxt[1] if nxt else 0
                    fr[s], fr[s + 1] = (nid << 1) | 1, t[1]
                    aux |= 1 << (s // 2)
                    i, s = i + (2 if nxt else 1), s + 2
                    done = nxt is None
                else:
                    fr[s] = t[1] & 0xFE
                    aux |= (t[1] & 1) << (s // 2)
                    i, s = i + 1, s + 1
        fr[15] = aux
        frames.append(fr)
    return frames


def covers(traces):
    """The seed's traces exercise the delayed ID change, an ID in byte 14,
    two records of one ID in a row and a padded last frame."""
    frames = [f for tr in traces for f in format_trace(tr)]
    delayed = any(f[s] & 1 and (f[15] >> (s // 2)) & 1 for f in frames for s in range(0, 14, 2))
    id14 = any(f[14] & 1 and f[14] != 1 for f in frames)
    same = any(a[0] == b[0] for tr in traces for a, b in zip(tr, tr[1:]))
    padded = any(0x01 in f[0:15:2] for f in frames)
    return delayed and id14 and same and padded


def pick_seed():
    seed = 1
    while not covers(make_traces(seed)):
        seed += 1
    return seed


SEED = pick_seed()
TRACES = make_traces(SEED)


def frames_ref(records):
    return math.ceil((sum(len(d) for _, d in records) + len(records)) / 15)


def run_cycles(traces, clk_hz, host_gap=pj.HOST_GAP):
    """TASK.md's run length: 64 cycles a host byte, then 40 bit periods and
    14 bit periods for each of B bytes, B = sum over traces of 4 + 20 F,
    F = ceil((D + R) / 15)."""
    b = sum(4 + 20 * frames_ref(tr) for tr in traces)
    return host_gap * len(host_bytes(traces)) + div(clk_hz) * (40 + 14 * b)


# ---------------------------------------------------------------- frames

def parse_items(wire):
    """[(kind, index into wire)] with kind 'sync' or 'frame', or raise
    AssertionError: the line must start with a full sync and then hold only
    full syncs and whole 16-byte frames (KT30.6, KT30.7, KT30.10)."""
    items, p, synced = [], 0, False
    while p < len(wire):
        if wire[p:p + 4] == SYNC:
            items.append(("sync", p))
            p, synced = p + 4, True
            continue
        assert synced, "byte %d (0x%02x) comes before the first full sync" % (p, wire[p])
        assert len(wire) - p >= 16, "the line ends with %d bytes of a frame: %s" % (
            len(wire) - p, bytes(wire[p:]).hex())
        items.append(("frame", p))
        p += 16
    return items


def unformat(frames):
    """Decode frames as KT30.1 to KT30.3 say: [(frame index, id, byte)] for
    every data byte (null ID included), plus rule problems."""
    out, probs, cur = [], [], None
    last_change = None                    # (frame, id) waiting for its first data byte
    for k, f in enumerate(frames):
        aux = f[15]
        for s in range(0, 15, 2):
            a = (aux >> (s // 2)) & 1
            pending = None
            if f[s] & 1:
                nid = f[s] >> 1
                if nid != 0 and not 0x01 <= nid <= 0x6F:
                    probs.append("frame %d byte %d: ID 0x%02x is reserved or special (KT30.8)" % (k, s, nid))
                if s == 14 and a:
                    probs.append("frame %d: ID in byte 14 with aux bit 7 set (KT30.3)" % k)
                if last_change and last_change[1] != 0:
                    probs.append("frame %d byte %d: ID 0x%02x had no data byte (KT30.4)" % (k, s, last_change[1]))
                if a and s < 14:
                    pending = nid
                else:
                    cur, last_change = nid, (k, nid)
            else:
                out.append((k, cur, f[s] | a))
                last_change = None
            if s < 14:
                out.append((k, cur, f[s + 1]))
                last_change = None
                if pending is not None:
                    cur, last_change = pending, (k, pending)
    return out, probs


def structure_problems(wire, traces):
    """What the decoder does not check, read from the line's bytes: the
    framing above, the ID rules, each trace flushed with the null ID and
    the next one starting after a full sync with its ID in byte 0."""
    try:
        items = parse_items(wire)
    except AssertionError as e:
        return [str(e)]
    frames = [wire[p:p + 16] for kind, p in items if kind == "frame"]
    after_sync = [i > 0 and items[i - 1][0] == "sync" for i, (kind, _) in enumerate(items) if kind == "frame"]
    data, probs = unformat(frames)
    real = [(k, sid, b) for k, sid, b in data if sid not in (0, None)]
    if any(sid is None for _, sid, _ in data):
        probs.append("data before any ID")
    want = expected(traces)
    if [(sid, b) for _, sid, b in real] != want:
        probs.append("the frames carry %s, not %s" % ([(hex(a), hex(b)) for _, a, b in real][:12],
                                                       [(hex(a), hex(b)) for a, b in want][:12]))
        return probs
    n = 0
    for t, tr in enumerate(traces):
        first = real[n][0]                         # the frame of the trace's first data byte
        if not after_sync[first]:
            probs.append("trace %d: its first frame (%d) does not directly follow a full sync" % (t, first))
        if frames[first][0] != (tr[0][0] << 1) | 1 or (frames[first][15] & 1):
            probs.append("trace %d: byte 0 of its first frame is not ID 0x%02x with aux bit 0" % (t, tr[0][0]))
        n += sum(len(d) for _, d in tr)
        last = real[n - 1][0]
        if n < len(real) and real[n][0] == last:
            probs.append("trace %d: its last frame (%d) also carries the next trace's data" % (t, last))
    return probs


# ---------------------------------------------------------------- the wire

def uart_edges(items, clk_hz, inner_idle=MAX_IDLE_BITS, outer_idle=8):
    """The judge's waveform for a list of ('sync'|'frame', bytes): 8N1, idle
    high, least significant bit first (KT30.14), with inner_idle bit periods
    of idle between the bytes of a frame or sync and outer_idle before each
    sync or frame. The line rises at cycle 1, LEAD_BITS before anything."""
    d = div(clk_hz)
    edges, t = [(0, 0), (1, 1)], 1 + LEAD_BITS * d
    first = True
    for kind, data in items:
        if not first:
            t += outer_idle * d
        for j, b in enumerate(data):
            if j:
                t += inner_idle * d
            for i, v in enumerate([0] + [(b >> k) & 1 for k in range(8)] + [1]):
                if edges[-1][1] != v:
                    edges.append((t + i * d, v))
            t += 10 * d
        first = False
    return edges, t + 20 * d


def model_items(traces, extra_sync=True):
    items = []
    for tr in traces:
        frs = format_trace(tr)
        items.append(("sync", SYNC))
        for j, f in enumerate(frs):
            if extra_sync and j == 1:
                items.append(("sync", SYNC))       # an optional sync between frames
            items.append(("frame", f))
    return items


def read_wire(edges, clk_hz):
    """([(start cycle, byte)], problems): the bytes on the line read from its
    edges, with the bit timing checks (TASK.md, timing)."""
    d = div(clk_hz)
    probs, out = [], []
    cyc = [c for c, _ in edges]

    def level(c):
        lo, hi = 0, len(edges) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if edges[mid][0] <= c:
                lo = mid
            else:
                hi = mid - 1
        return edges[lo][1]

    rise = next((c for c, v in edges if c > 0 and v == 1), None)
    if rise is None:
        return [], ["the line never goes high"]
    falls = [c for c, v in edges if v == 0 and c > rise]
    if falls and falls[0] < rise + LEAD_BITS * d - 1:
        probs.append("first start bit %d cycles after the line rose, under %d bit periods" % (falls[0] - rise, LEAD_BITS))
    t_min = rise
    for c0 in falls:
        if c0 < t_min:
            continue
        bits = [level(c0 + (k + 0.5) * d) for k in range(10)]
        if bits[9] != 1:
            probs.append("byte at %d: stop bit low" % c0)
        for c in cyc:
            if c0 < c < c0 + 10 * d - 1:
                off = c - c0
                if abs(off - round(off / d) * d) > 1:
                    probs.append("byte at %d: edge %d cycles in, off the %d-cycle bit grid" % (c0, off, d))
        out.append((c0, sum(b << k for k, b in enumerate(bits[1:9]))))
        t_min = c0 + 10 * d - 1
    return out, probs


def timing_problems(edges, clk_hz):
    wire, probs = read_wire(edges, clk_hz)
    d = div(clk_hz)
    try:
        items = parse_items([b for _, b in wire])
    except AssertionError as e:
        return probs + [str(e)]
    for kind, p in items:
        if kind != "frame":
            continue
        for j in range(p, p + 15):
            gap = wire[j + 1][0] - wire[j][0] - 10 * d
            if gap > MAX_IDLE_BITS * d + 1:
                probs.append("frame at byte %d: %.1f bit periods of idle after its byte %d" % (p, gap / d, j - p))
    return probs


# ---------------------------------------------------------------- sigrok

def stack(clk_hz, sid):
    return ["uart:rx=swo:baudrate=%d" % round(clk_hz / div(clk_hz)), "arm_tpiu:stream=%d" % sid]


def decoded(vcd, clk_hz, ids):
    """(wire bytes, [(source id, byte)] by time, problems) from sigrok."""
    data, probs, wire = [], [], None
    streams = []
    for sid in sorted(set(ids)):
        anns = pj.decode(vcd, stack(clk_hz, sid))
        probs += ["%s %s: %s" % (a.pd, a.row, a.text) for a in anns
                  if "arning" in a.row or "reak" in a.row or "rror" in a.text]
        if wire is None:
            wire = [int(a.text, 16) for a in anns
                    if a.pd.startswith("uart") and a.row == "RX data" and re.fullmatch(r"[0-9A-F]{2}", a.text)]
            streams = [(a.start, a.end, a.text) for a in anns if a.row == "Current streams"]
        for a in anns:
            if a.row == "Stream data":
                data.append((a.start, sid, int(a.text, 16)))
                cover = [s for s in streams if s[0] <= a.start < s[1]]
                if cover and cover[0][2] != "Stream %d" % sid or not cover and streams and a.start < streams[-1][1]:
                    probs.append("data 0x%02x of stream %d at %.0f ns lies under %s" % (
                        data[-1][2], sid, a.start, cover[0][2] if cover else "no stream"))
    data.sort()
    got = [(sid, b) for _, sid, b in data]
    return wire or [], got, probs, [s[2] for s in streams]


def collapse(xs):
    return [x for i, x in enumerate(xs) if i == 0 or xs[i - 1] != x]


def judge_recording(vcd, clk_hz, traces):
    """All the decode-side checks; returns a list of problems (empty: pass)."""
    want = expected(traces)
    wire, got, probs, streams = decoded(vcd, clk_hz, [sid for tr in traces for sid, _ in tr])
    if got != want:
        probs.append("sent %s, sigrok read %s" % (["%02x:%02x" % x for x in want], ["%02x:%02x" % x for x in got]))
    ids = collapse([sid for tr in traces for sid, _ in tr])
    row = collapse([int(s.split()[1]) for s in streams])
    if row not in (ids, ids[:-1]):
        probs.append("stream row %s, records %s" % (row, ids))
    return probs + structure_problems(wire, traces)


# ---------------------------------------------------------------- runs

_RUNS = {}


def run_fw(clk_hz, path=None, traces=TRACES):
    key = (clk_hz, path)
    if key not in _RUNS:
        p = path or pj.fw_path(FW)
        if not os.path.exists(p):
            pytest.fail("%s does not exist yet (the firmware under test)" % p)
        rig = pj.Rig(p, clk_hz)
        rig.send(host_bytes(traces))
        rig.run(cycles=run_cycles(traces, clk_hz))
        _RUNS[key] = rig
    return _RUNS[key]


def no_fault_lines(text):
    return [ln for ln in text.splitlines() if re.match(r"\s*(LATE|UNBOUNDED|LIMIT)\b", ln)]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS + (RTL_CLK_HZ,))
def test_arm_tpiu_fits(clk_hz):
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet" % path)
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    assert not no_fault_lines(report), report
    p = subprocess.run([sys.executable, os.path.join(os.path.dirname(pj.__file__), "keyerasm.py"), path,
                        "--check-timing"], capture_output=True, text=True, timeout=120)
    out = p.stdout + p.stderr
    assert p.returncode == 0 and not no_fault_lines(out), out


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_arm_tpiu_decodes(clk_hz, tmp_path):
    rig = run_fw(clk_hz)
    probs = judge_recording(rig.vcd(tmp_path / "swo.vcd", PINS), clk_hz, TRACES)
    assert not probs, probs[:8]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_arm_tpiu_timing(clk_hz):
    rig = run_fw(clk_hz)
    probs = timing_problems(rig.edges(SWO), clk_hz)
    assert not probs, probs[:8]


@pj.need_sigrok()
def test_arm_tpiu_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig = run_fw(clk)
    e = rig.edges(SWO)
    wire, _ = read_wire(e, clk)
    first = next((p for kind, p in parse_items([b for _, b in wire]) if kind == "frame"), None)
    assert first is not None, "no frame on the line"
    c0, d = wire[first + 1][0], div(clk)          # byte 1 of the first frame
    broken = pj.invert(e, c0 + 4 * d, c0 + 5 * d)    # its data bit 3
    _, got, _, _ = decoded(rig.vcd(tmp_path / "b.vcd", PINS, edges={"swo": broken}), clk,
                           [sid for tr in TRACES for sid, _ in tr])
    assert got != expected(TRACES)


@pj.need_sigrok()
def test_arm_tpiu_selfcheck_model(tmp_path):
    # the specification's own example frame (KT30.16) reads as its Table D4-2
    clk = pj.CLOCKS[0]
    example = [0x07, 0xAA, 0xA6, 0xA7, 0x2B, 0xA8, 0x54, 0x52, 0x52, 0x54, 0x07, 0xCA, 0xC6, 0xC7, 0xC8, 0x1C]
    assert format_trace([(0x03, bytes([0xAA, 0xA6, 0xA7, 0xA8])), (0x15, bytes([0x55, 0x52, 0x53, 0x54])),
                         (0x03, bytes([0xCA, 0xC6, 0xC7, 0xC8]))]) == [example]
    e, t = uart_edges([("sync", SYNC), ("frame", example)], clk)
    _, got, probs, _ = decoded(pj.write_vcd(tmp_path / "ex.vcd", clk, {"swo": e}, t), clk, [0x03, 0x15])
    assert got == [(3, 0xAA), (3, 0xA6), (3, 0xA7), (3, 0xA8), (0x15, 0x55), (0x15, 0x52), (0x15, 0x53),
                   (0x15, 0x54), (3, 0xCA), (3, 0xC6), (3, 0xC7), (3, 0xC8)] and not probs
    # the judge's waveform of the test traces, at the limits TASK.md gives, passes
    for clk in pj.CLOCKS:
        e, t = uart_edges(model_items(TRACES), clk)
        assert t <= run_cycles(TRACES, clk), (t, run_cycles(TRACES, clk))
        assert not timing_problems(e, clk), timing_problems(e, clk)[:5]
        probs = judge_recording(pj.write_vcd(tmp_path / "m.vcd", clk, {"swo": e}, t), clk, TRACES)
        assert not probs, probs[:5]
    # broken copies fail: a data bit, a byte of idle too many inside a frame,
    # a halfword sync between frames (the pinned decoder keeps it as frame bytes)
    clk = pj.CLOCKS[0]
    d = div(clk)
    e, t = uart_edges(model_items(TRACES), clk)
    wire, _ = read_wire(e, clk)
    broken = pj.invert(e, wire[5][0] + 4 * d, wire[5][0] + 5 * d)
    assert judge_recording(pj.write_vcd(tmp_path / "b.vcd", clk, {"swo": broken}, t), clk, TRACES)
    e2, t2 = uart_edges(model_items(TRACES), clk, inner_idle=6)
    assert timing_problems(e2, clk)
    assert sigrok_misreads(pj.write_vcd(tmp_path / "g.vcd", clk, {"swo": e2}, t2), clk)
    assert judge_recording(pj.write_vcd(tmp_path / "g.vcd", clk, {"swo": e2}, t2), clk, TRACES)
    items = model_items(TRACES, extra_sync=False)
    items.insert(2, ("sync", [0xFF, 0x7F]))
    e3, t3 = uart_edges(items, clk, outer_idle=0)
    assert sigrok_misreads(pj.write_vcd(tmp_path / "h.vcd", clk, {"swo": e3}, t3), clk)
    assert judge_recording(pj.write_vcd(tmp_path / "h.vcd", clk, {"swo": e3}, t3), clk, TRACES)
    # the bench analyser's 1 MS/s recording of rtl_case's message still reads
    case = rtl_case(pj.CLOCKS[1])
    tr = RTL_TRACES
    e4, t4 = uart_edges(model_items(tr, extra_sync=False), pj.CLOCKS[1])
    assert t4 <= case["cycles"]
    assert not judge_recording(pj.write_vcd(tmp_path / "s.vcd", pj.CLOCKS[1], {"swo": e4}, t4, res_ns=1000),
                               pj.CLOCKS[1], tr)


def sigrok_misreads(vcd, clk_hz):
    """sigrok itself (not only the judge's framing check) reads other content."""
    return decoded(vcd, clk_hz, [sid for tr in TRACES for sid, _ in tr])[1] != expected(TRACES)


@pj.need_sigrok()
def test_arm_tpiu_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig = run_fw(pj.CLOCKS[0], str(null))
    assert judge_recording(rig.vcd(tmp_path / "n.vcd", PINS), pj.CLOCKS[0], TRACES)


RTL_TRACES = [[(0x05, b"Ke"), (0x22, b"yer"), (0x05, b"\x00\xff")]]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (at RTL_CLK_HZ) and the bench run (at the board's
    50 MHz): one trace of three records, 14 inbox bytes, one sync and one
    frame on the line. check() reads only the recording."""
    clk = clk_hz
    traces = RTL_TRACES

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            probs = judge_recording(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), clk, traces)
        assert not probs, probs[:8]

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=host_bytes(traces), models=[],
                cycles=run_cycles(traces, clk, host_gap=0), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_arm_tpiu_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    assert case["cycles"] < 200_000 and len(case["inbox"]) <= 16
    path = pj.fw_path(case["fw"])
    if not os.path.exists(path):
        pytest.fail("%s does not exist yet" % path)
    rig = pj.Rig(path, case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
