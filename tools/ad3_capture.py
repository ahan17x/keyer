"""Scripted captures with the Digilent Analog Discovery 3 (AD3), through the
WaveForms SDK (dwf), and readers for the files they and WaveForms write.

    python3 tools/ad3_capture.py info
    python3 tools/ad3_capture.py record -o captures/melody.vcd --seconds 60
    python3 tools/ad3_capture.py record -o captures/uart.vcd --seconds 0.1 \\
        --stim uart:0:31250:90,3C,64
    python3 tools/ad3_capture.py record -o captures/sq.vcd --seconds 0.1 --stim square:1:440
    python3 tools/ad3_capture.py decode captures/uart.vcd --uart 0 --baud 31250
    python3 tools/ad3_capture.py decode captures/sq.vcd --freq 1

record: the Logic Analyzer (Digital-In) in record mode (acqmodeRecord),
DIO 0-7 as 8-bit samples, no trigger, streaming to the Mac, and the result
written as a VCD of transitions only (timescale 1 ns). Lost or corrupt
samples are counted and make the command fail: a capture with holes is not
evidence. The default rate is 500 kS/s: half of the "about 1M samples/sec"
the help gives for record mode over USB (FACTS M15), 16 samples a MIDI bit
at 31,250 baud, and 2 us steps on each buzzer edge.

--stim drives one DIO pin with Digital-Out while Digital-In records all of
them (the pins are shared, FACTS M16): uart:PIN:BAUD:HEX,HEX... sends 8N1
frames as a custom bit pattern (idle high, least significant bit first, as
MIDI does, FACTS M10), square:PIN:HZ a 50% square. The UART is a pattern
rather than the SDK's UART functions because those use Digital-In too.

The dwf library is taken from /Library/Frameworks/dwf.framework if it is
there, else from inside /Applications/WaveForms.app (FACTS M15).

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import csv
import os
import sys
import time

DWF_PATHS = [
    "/Library/Frameworks/dwf.framework/dwf",
    "/Applications/WaveForms.app/Contents/Frameworks/dwf.framework/dwf",
]

# dwfconstants.py (FACTS M16)
ACQMODE_RECORD = 3
TRIGSRC_NONE = 0
STATE_DONE = 2
OUT_TYPE_PULSE = 0
OUT_TYPE_CUSTOM = 1
OUT_IDLE_LOW = 1
OUT_IDLE_HIGH = 2
PARAM_ON_CLOSE = 4


class Ad3Error(Exception):
    pass


# ---- signals as transitions -----------------------------------------------------------
# A capture is (t_end_ns, [(t_ns, value), ...]) per channel name: the level at
# t = 0 first, then one entry per change.

def samples_to_edges(samples, rate, nbits=8):
    """Sample words (bit i = DIO i) at `rate` Hz to per-bit transitions."""
    ns = 1e9 / rate
    edges = {}
    prev = None
    for i, w in enumerate(samples):
        if prev is None:
            for b in range(nbits):
                edges[b] = [(0, (w >> b) & 1)]
        elif w != prev:
            ch = w ^ prev
            t = int(round(i * ns))
            for b in range(nbits):
                if (ch >> b) & 1:
                    edges[b].append((t, (w >> b) & 1))
        prev = w
    return int(round(len(samples) * ns)), edges


def write_vcd(path, t_end, edges, names=None, comment=""):
    """edges: {bit: [(t_ns, v), ...]}. Writes a VCD with 1 ns timescale."""
    names = names or {}
    bits = sorted(edges)
    ids = {b: chr(33 + i) for i, b in enumerate(bits)}
    events = sorted((t, b, v) for b in bits for t, v in edges[b])
    with open(path, "w") as f:
        f.write("$comment %s $end\n" % (comment or "ad3_capture.py"))
        f.write("$timescale 1 ns $end\n$scope module ad3 $end\n")
        for b in bits:
            f.write("$var wire 1 %s %s $end\n" % (ids[b], names.get(b, "dio%d" % b)))
        f.write("$upscope $end\n$enddefinitions $end\n")
        cur = None
        for t, b, v in events:
            if t != cur:
                f.write("#%d\n" % t)
                cur = t
            f.write("%d%s\n" % (v, ids[b]))
        f.write("#%d\n" % t_end)


def read_vcd(path):
    """Returns (t_end_ns, {name: [(t_ns, v), ...]}) for 1-bit signals. The
    timescale may be any of 1/10/100 s/ms/us/ns/ps/fs."""
    units = {"s": 1e9, "ms": 1e6, "us": 1e3, "ns": 1.0, "ps": 1e-3, "fs": 1e-6}
    scale, names, out, t = 1.0, {}, {}, 0
    if path.lower().endswith(".gz"):        # the recordings kept in git: edge-only, gzipped (bench_record)
        import gzip
        with gzip.open(path, "rt") as f:
            text = f.read()
    else:
        with open(path) as f:
            text = f.read()
    head, _, body = text.partition("$enddefinitions")
    toks = head.split()
    for i, tok in enumerate(toks):
        if tok == "$timescale":
            spec = "".join(toks[i + 1:toks.index("$end", i)])
            num = "".join(c for c in spec if c.isdigit())
            scale = int(num or 1) * units[spec[len(num):]]
        elif tok == "$var" and toks[i + 2] == "1":
            names[toks[i + 3]] = toks[i + 4]
            out[toks[i + 4]] = []
    t_end = 0
    for tok in body.split()[1:]:
        if tok.startswith("#"):
            t = int(round(int(tok[1:]) * scale))
            t_end = max(t_end, t)
        elif tok[0] in "01xXzZ" and tok[1:] in names:
            v = 1 if tok[0] == "1" else 0
            sig = out[names[tok[1:]]]
            if not sig or sig[-1][1] != v:
                sig.append((t, v))
    return t_end, out


def read_waveforms_csv(path):
    """A WaveForms Logic Analyzer CSV export (main.html 5.5: optional '#'
    comment lines, an optional header line, a time column). Accepts either
    one column per signal or a single bus column of integers (bit i =
    DIO i). Returns (t_end_ns, {name: [(t_ns, v), ...]}).

    The help does not show the Logic Analyzer's column layout, so this
    reader is checked against both layouts here and against a real export
    once there is one (FACTS M15)."""
    rows, header = [], None
    with open(path, newline="") as f:
        for row in csv.reader(f):
            if not row or not "".join(row).strip() or row[0].lstrip().startswith("#"):
                continue
            try:
                vals = [float(x) for x in row]
            except ValueError:
                if header is None and not rows:
                    header = [h.strip() for h in row]
                    continue
                raise Ad3Error("%s: cannot read the row %r" % (path, row))
            rows.append(vals)
    if not rows:
        raise Ad3Error("%s: no data rows" % path)
    ncol = len(rows[0])
    header = header or ["Time (s)"] + ["DIO %d" % i for i in range(ncol - 1)]
    tscale = 1e9
    h0 = header[0].lower()
    for unit, sc in (("(ms)", 1e6), ("(us)", 1e3), ("(ns)", 1.0)):
        if unit in h0:
            tscale = sc
    sigs = {}
    cols = header[1:]
    single_bus = len(cols) == 1 and any(v[1] > 1 for v in rows)
    names = ["DIO %d" % b for b in range(16)] if single_bus else cols
    for name in (names if single_bus else cols):
        sigs[name] = []
    t0 = rows[0][0]
    for r in rows:
        t = int(round((r[0] - t0) * tscale))
        if single_bus:
            word = int(r[1])
            levels = [(word >> b) & 1 for b in range(16)]
        else:
            levels = [int(v) & 1 for v in r[1:]]
        for name, v in zip(names, levels):
            s = sigs[name]
            if not s or s[-1][1] != v:
                s.append((t, v))
    if single_bus:
        sigs = {k: v for k, v in sigs.items() if len(v) > 1 or v[0][1]}
    dt = (rows[1][0] - rows[0][0]) * tscale if len(rows) > 1 else 0
    return int(round((rows[-1][0] - t0) * tscale + dt)), sigs


def changes_csv(src, dst):
    """A WaveForms Logic CSV with only the rows that matter: the comment
    and header lines, the first two samples (the sample period), every
    sample whose levels differ from the sample before it, and the last
    sample. read_waveforms_csv reads the same edges and the same end from
    it as from `src`, which it holds whole in memory: a 70 s recording at
    1 MS/s is 70 million rows. Read and written line by line. Returns the
    count of data rows kept."""
    kept, n, prev, last, wrote = 0, 0, None, None, None
    with open(src, "rb") as f, open(dst, "wb") as out:
        for ln in f:
            c = ln[:1]
            if not (c.isdigit() or c in b"-+."):        # a comment, a blank line or the header
                out.write(ln)
                continue
            d = ln[ln.find(b","):]
            n += 1
            if d != prev or n == 2:
                out.write(ln)
                kept += 1
                prev, wrote = d, ln
            last = ln
        if last is not None and last is not wrote:
            out.write(last)
            kept += 1
    return kept


def read_capture(path):
    if path.lower().endswith((".vcd", ".vcd.gz")):
        return read_vcd(path)
    return read_waveforms_csv(path)


def signal(sigs, key):
    """Look a channel up by name or by DIO number."""
    if key in sigs:
        return sigs[key]
    # WaveForms 3.24.4 names its CSV columns "DIO  0" (two spaces): compare
    # without spaces or case (BUGS 81)
    want = {("dio%s" % key).lower(), str(key).replace(" ", "").lower()}
    for name in sigs:
        if name.replace(" ", "").lower() in want:
            return sigs[name]
    raise Ad3Error("no channel %r (have: %s)" % (key, ", ".join(sorted(sigs))))


def level_at(edges, t):
    v = edges[0][1]
    for te, ve in edges:
        if te > t:
            break
        v = ve
    return v


def uart_decode(edges, t_end, baud):
    """8N1, idle high, least significant bit first, sampled mid-bit from
    each falling start edge. Returns [(t_start_ns, byte, framing_ok)]."""
    bit = 1e9 / baud
    out = []
    i, n = 0, len(edges)
    t_free = -1
    while i < n:
        t, v = edges[i]
        i += 1
        if v != 0 or t < t_free or i == 1 and t == 0:
            continue
        if t + 9.5 * bit > t_end:
            break
        j = i - 1
        vals = []
        for k in range(10):
            ts = t + (k + 0.5) * bit
            while j + 1 < n and edges[j + 1][0] <= ts:
                j += 1
            vals.append(edges[j][1])
        byte = sum(b << k for k, b in enumerate(vals[1:9]))
        out.append((t, byte, vals[0] == 0 and vals[9] == 1))
        t_free = t + 9.5 * bit
    return out


def square_stats(edges):
    """Frequency from rising edges: (count of periods, mean Hz, min and
    max single-period Hz)."""
    rises = [t for t, v in edges[1:] if v == 1]
    if len(rises) < 2:
        return 0, None, None, None
    per = [b - a for a, b in zip(rises, rises[1:])]
    mean = (rises[-1] - rises[0]) / (len(rises) - 1)
    return len(per), 1e9 / mean, 1e9 / max(per), 1e9 / min(per)


def uart_bits(data, idle_bits=2):
    """8N1 frames as a bit list, idle high before and after."""
    bits = [1] * idle_bits
    for b in data:
        bits += [0] + [(b >> k) & 1 for k in range(8)] + [1]
    return bits + [1] * idle_bits


def pack_bits(bits):
    """FDwfDigitalOutDataSet's order: the first bit sent is bit 0 of byte 0
    (FACTS M16)."""
    out = [0] * ((len(bits) + 7) // 8)
    for i, b in enumerate(bits):
        out[i // 8] |= b << (i % 8)
    return out


# ---- the device ---------------------------------------------------------------------

def load_dwf():
    from ctypes import cdll
    for p in DWF_PATHS:
        if os.path.exists(p):
            return cdll.LoadLibrary(p), p
    raise Ad3Error("no dwf library: install WaveForms (docs/SETUP.md)")


def _err(dwf):
    from ctypes import create_string_buffer
    e = create_string_buffer(512)
    dwf.FDwfGetLastErrorMsg(e)
    return e.value.decode(errors="replace").strip()


def info():
    from ctypes import byref, c_int, create_string_buffer
    dwf, path = load_dwf()
    v = create_string_buffer(32)
    dwf.FDwfGetVersion(v)
    n = c_int()
    dwf.FDwfEnum(c_int(0), byref(n))
    lines = ["dwf %s (%s)" % (v.value.decode(), path), "devices: %d" % n.value]
    for i in range(n.value):
        name, sn = create_string_buffer(64), create_string_buffer(32)
        dwf.FDwfEnumDeviceName(c_int(i), name)
        dwf.FDwfEnumSN(c_int(i), sn)
        lines.append("  %d: %s %s" % (i, name.value.decode(), sn.value.decode()))
    if n.value == 0:
        lines.append("error: " + (_err(dwf) or "(none)"))
    return n.value, "\n".join(lines)


def _open(dwf):
    from ctypes import byref, c_int
    h = c_int()
    dwf.FDwfParamSet(c_int(PARAM_ON_CLOSE), c_int(1))      # 0 continue, 1 stop, 2 shutdown
    dwf.FDwfDeviceOpen(c_int(-1), byref(h))
    if h.value == 0:
        raise Ad3Error("cannot open the AD3: " + _err(dwf))
    return h


def _stimulus(dwf, h, stim):
    from ctypes import byref, c_double, c_int, c_ubyte
    kind, pin, rest = stim[0], stim[1], stim[2:]
    hz = c_double()
    dwf.FDwfDigitalOutInternalClockInfo(h, byref(hz))
    dwf.FDwfDigitalOutEnableSet(h, c_int(pin), c_int(1))
    if kind == "square":
        div = max(1, int(round(hz.value / (2 * rest[0]))))
        dwf.FDwfDigitalOutTypeSet(h, c_int(pin), c_int(OUT_TYPE_PULSE))
        dwf.FDwfDigitalOutDividerSet(h, c_int(pin), c_int(div))
        dwf.FDwfDigitalOutCounterSet(h, c_int(pin), c_int(1), c_int(1))
        return hz.value / (2 * div)
    baud, data = rest
    bits = uart_bits(data)
    packed = pack_bits(bits)
    buf = (c_ubyte * len(packed))(*packed)
    div = max(1, int(round(hz.value / baud)))
    dwf.FDwfDigitalOutTypeSet(h, c_int(pin), c_int(OUT_TYPE_CUSTOM))
    dwf.FDwfDigitalOutIdleSet(h, c_int(pin), c_int(OUT_IDLE_HIGH))
    dwf.FDwfDigitalOutDividerSet(h, c_int(pin), c_int(div))
    dwf.FDwfDigitalOutDataSet(h, c_int(pin), byref(buf), c_int(len(bits)))
    dwf.FDwfDigitalOutRunSet(h, c_double(len(bits) * div / hz.value))
    dwf.FDwfDigitalOutRepeatSet(h, c_int(1))
    return hz.value / div


def record(seconds, rate=500_000, stim=None, progress=None):
    """Record DIO 0-7. Returns (samples, actual rate, info dict)."""
    from ctypes import byref, c_double, c_int, c_ubyte
    dwf, _ = load_dwf()
    h = _open(dwf)
    try:
        hz = c_double()
        dwf.FDwfDigitalInInternalClockInfo(h, byref(hz))
        div = max(1, int(round(hz.value / rate)))
        rate = hz.value / div
        n = int(round(seconds * rate))
        dwf.FDwfDigitalInAcquisitionModeSet(h, c_int(ACQMODE_RECORD))
        dwf.FDwfDigitalInDividerSet(h, c_int(div))
        dwf.FDwfDigitalInSampleFormatSet(h, c_int(8))
        dwf.FDwfDigitalInTriggerSourceSet(h, c_ubyte(TRIGSRC_NONE))
        dwf.FDwfDigitalInTriggerPositionSet(h, c_int(n))
        dwf.FDwfDigitalInTriggerPrefillSet(h, c_int(0))
        info_out = {"rate": rate, "divider": div, "lost": 0, "corrupt": 0}
        if stim:
            info_out["stim_rate"] = _stimulus(dwf, h, stim)
        dwf.FDwfDigitalInConfigure(h, c_int(0), c_int(1))
        if stim:
            dwf.FDwfDigitalOutConfigure(h, c_int(1))
        buf = (c_ubyte * n)()
        got = 0
        sts = c_ubyte()
        avail, lost, corrupt = c_int(), c_int(), c_int()
        t0 = time.time()
        while got < n:
            if dwf.FDwfDigitalInStatus(h, c_int(1), byref(sts)) == 0:
                raise Ad3Error("status: " + _err(dwf))
            dwf.FDwfDigitalInStatusRecord(h, byref(avail), byref(lost), byref(corrupt))
            info_out["lost"] += lost.value
            info_out["corrupt"] += corrupt.value
            k = min(avail.value, n - got)
            if k:
                # as DigitalIn_Record.py: bytes from the start of this status's new data
                dwf.FDwfDigitalInStatusData2(h, byref(buf, got), c_int(0), c_int(k))
                got += k
            elif sts.value == STATE_DONE:
                break
            if progress and time.time() - t0 > 1:
                progress(got, n)
                t0 = time.time()
        info_out["samples"] = got
        return bytes(buf[:got]), rate, info_out
    finally:
        dwf.FDwfDigitalOutReset(h)
        dwf.FDwfDeviceClose(h)


# ---- command line ---------------------------------------------------------------------

def _parse_stim(s):
    parts = s.split(":")
    if parts[0] == "square" and len(parts) == 3:
        return ("square", int(parts[1]), float(parts[2]))
    if parts[0] == "uart" and len(parts) == 4:
        return ("uart", int(parts[1]), float(parts[2]), [int(x, 16) for x in parts[3].split(",")])
    raise argparse.ArgumentTypeError("uart:PIN:BAUD:HEX,HEX... or square:PIN:HZ")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info", help="the dwf version and the devices it sees")
    r = sub.add_parser("record", help="record DIO 0-7 to a VCD")
    r.add_argument("-o", "--output", required=True)
    r.add_argument("--seconds", type=float, required=True)
    r.add_argument("--rate", type=float, default=500_000)
    r.add_argument("--stim", type=_parse_stim)
    r.add_argument("--name", action="append", default=[], metavar="BIT=NAME",
                   help="name a channel in the VCD, e.g. 0=midi")
    d = sub.add_parser("decode", help="decode a VCD or WaveForms CSV")
    d.add_argument("file")
    d.add_argument("--uart", help="channel (DIO number or name)")
    d.add_argument("--baud", type=float, default=31250)
    d.add_argument("--freq", help="channel for a frequency")
    a = ap.parse_args(argv)

    try:
        if a.cmd == "info":
            n, text = info()
            print(text)
            return 0 if n else 1
        if a.cmd == "record":
            samples, rate, inf = record(a.seconds, a.rate, a.stim,
                                        lambda g, n: print("  %d of %d samples" % (g, n), file=sys.stderr))
            names = dict((int(k), v) for k, v in (x.split("=", 1) for x in a.name))
            t_end, edges = samples_to_edges(samples, rate)
            write_vcd(a.output, t_end, edges, names,
                      "AD3 record %.0f S/s, %d samples, lost %d, corrupt %d"
                      % (rate, inf["samples"], inf["lost"], inf["corrupt"]))
            print("%s: %d samples at %.0f S/s, lost %d, corrupt %d"
                  % (a.output, inf["samples"], rate, inf["lost"], inf["corrupt"]))
            if "stim_rate" in inf:
                print("stimulus at %.6f Hz" % inf["stim_rate"])
            short = inf["samples"] < int(round(a.seconds * rate))
            return 1 if inf["lost"] or inf["corrupt"] or short else 0
        t_end, sigs = read_capture(a.file)
        if a.uart is not None:
            for t, b, ok in uart_decode(signal(sigs, a.uart), t_end, a.baud):
                print("%12.6f ms  %02X%s" % (t / 1e6, b, "" if ok else "  framing error"))
        if a.freq is not None:
            n, mean, lo, hi = square_stats(signal(sigs, a.freq))
            if not n:
                print("no periods")
                return 1
            print("%d periods, mean %.4f Hz (single periods %.4f to %.4f Hz)" % (n, mean, lo, hi))
        return 0
    except Ad3Error as e:
        print("ad3_capture: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
