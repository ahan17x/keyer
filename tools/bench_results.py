"""What the bench runs of docs/BENCH.md 8.11 and 8.12 commit: the raw
results, in a tracked directory, in a size that belongs in git.

    python3 tools/bench_results.py vcd captures/wf/NAME.csv bench_results/RUN/NAME.vcd.gz
    python3 tools/bench_results.py csv bench_results/RUN/NAME.vcd.gz captures/NAME.csv

`captures/` is gitignored (the recordings there are tens to hundreds of
megabytes), so each run writes what is committed under
`bench_results/RUN/` (RUN is the run's name, `devices` for 8.11,
`usb_keyboard` for 8.12; a later run of the same name first moves the
earlier run's directory aside to `RUN.attempt1`, `RUN.attempt2` and on,
so every attempt is kept and the newest is always `RUN`):

- `terminal.log`: everything the command printed, as printed;
- `verdict.json`: the BUILD, the predictions, every check and its result;
- `*.sigrok.txt`: sigrok's annotations the verdict was read from, one per
  line (start and end in ns, decoder, row, text);
- `*.status`: the WaveForms script's own status lines (the device, the
  mode, the rate and the number of samples it really used);
- a buffer recording (32 Ki samples) as the WaveForms CSV itself, gzipped
  (`NAME.csv.gz`, about 50 to 150 kB);
- a Record-mode recording (millions of samples, mostly unchanged) as an
  edge-only VCD, gzipped (`NAME.vcd.gz`).

The VCD conversion is lossless for every channel the CSV has. A sample k
of a WaveForms CSV is row k after the header; the VCD's time of sample k is
k times the sample period, in a timescale that divides the period exactly
when the period is a whole number of nanoseconds (1 us at 1 MS/s and at
250 kS/s, 10 ns at 25 MS/s), else 1 ns with the period rounded (still
lossless: k = round(t / period) while the period is over 1 ns). Every
channel's level at sample 0 is written, then each change at the sample
where it is first seen, and the end is the time of sample n (one past the
last). The CSV's comment lines, its header, the rate, the sample count and
the first sample's time are kept in the VCD's $comment block, so `csv`
writes the same table back: the same header and the same 0/1 columns, row
for row; only the time column is recomputed (k / rate from the first
time), which WaveForms writes rounded. tools/test_bench_peers.py checks
this on CSVs in both of WaveForms' time conventions.

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import contextlib
import gzip
import io
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RESULTS = "bench_results"          # under ROOT; tracked (not in .gitignore)


class ResultsError(Exception):
    pass


# ---------------------------------------------------------------- the directory

def run_dir(name, root=None):
    """bench_results/NAME under the repo (root: the tools' ROOT), created
    empty; an earlier run's files there are moved to NAME.attemptK first."""
    d = os.path.join(root or ROOT, RESULTS, name)
    if os.path.isdir(d) and os.listdir(d):
        k = 1
        while os.path.exists("%s.attempt%d" % (d, k)):
            k += 1
        os.rename(d, "%s.attempt%d" % (d, k))
        print("the earlier %s run is kept as %s" % (name, rel("%s.attempt%d" % (d, k), root)))
    os.makedirs(d, exist_ok=True)
    return d


def rel(path, root=None):
    return os.path.relpath(path, root or ROOT)


class Tee(io.TextIOBase):
    """stdout to the terminal and to a log file."""

    def __init__(self, real, f):
        self.real, self.f = real, f

    def write(self, s):
        self.real.write(s)
        self.f.write(s)
        return len(s)

    def flush(self):
        self.real.flush()
        self.f.flush()


@contextlib.contextmanager
def terminal_log(path):
    """Everything printed inside the block also goes to `path` (written
    fresh)."""
    with open(path, "w") as f:
        old = sys.stdout
        sys.stdout = Tee(old, f)
        try:
            yield
        finally:
            sys.stdout.flush()
            sys.stdout = old


def save_json(path, obj):
    with open(path, "w") as f:
        json.dump(obj, f, indent=1, sort_keys=False)
        f.write("\n")
    return path


def gzip_file(src, dst):
    """A byte-for-byte gzip of src (mtime 0, so the same file gives the same
    bytes)."""
    with open(src, "rb") as fi, open(dst, "wb") as raw:
        with gzip.GzipFile(filename=os.path.basename(src), mode="wb", fileobj=raw, mtime=0) as fo:
            shutil.copyfileobj(fi, fo)
    return dst


def copy_if(src, dst):
    if os.path.exists(src):
        shutil.copyfile(src, dst)
        return dst
    return None


def write_annotations(path, anns):
    """sigrok annotations (proto_judge.Ann) as text, one per line."""
    with open(path, "w") as f:
        for a in anns:
            f.write("%.0f %.0f %s %s %s\n" % (a.start, a.end, a.pd, a.row, a.text.replace("\n", " ")))
    return path


def open_text(path):
    """A text file, gzipped or not."""
    if path.endswith(".gz"):
        return io.TextIOWrapper(gzip.open(path, "rb"), newline="")
    return open(path, newline="")


# ---------------------------------------------------------------- WaveForms CSVs

def _rate_from_comments(comments):
    for c in comments:
        s = c.lstrip("#").strip()
        if s.lower().startswith("sample rate:"):
            v = s.split(":", 1)[1].strip().lower().replace("hz", "").strip()
            try:
                return float(v)
            except ValueError:
                return None
    return None


class Table:
    """A WaveForms Logic CSV read as samples: `comments` (the # lines, as
    written), `header` (the column names, the time column first), `names`
    (the channel columns), `rate` (Hz), `n` (samples), `t_first` (the
    first sample's time, s) and `edges` {name: [(k, v), ...]}: the level
    at sample 0, then (sample, level) at each change."""

    def __init__(self):
        self.comments, self.header, self.names = [], None, []
        self.rate, self.n, self.t_first, self.t_second = None, 0, None, None
        self.edges = {}

    def edges_ns(self, name):
        p = 1e9 / self.rate
        return [(int(round(k * p)), v) for k, v in self.edges[name]]

    def t_end_ns(self):
        return int(round(self.n * 1e9 / self.rate))

    def samples(self, name):
        """The full 0/1 column (for the tests)."""
        out = []
        e = self.edges[name]
        for i, (k, v) in enumerate(e):
            k1 = e[i + 1][0] if i + 1 < len(e) else self.n
            out += [v] * (k1 - k)
        return out


def read_csv(path):
    """A WaveForms Logic CSV (plain or .gz), streamed: one column per DIO
    line, as WaveForms 3.24 writes it (tools/ad3_capture.py reads the same
    layout into memory; this keeps only the changes)."""
    t = Table()
    last = None
    with open_text(path) as f:
        for line in f:
            s = line.rstrip("\r\n")
            if not s.strip():
                continue
            if s.lstrip().startswith("#"):
                if t.header is None:
                    t.comments.append(s)
                continue
            cells = [c.strip() for c in s.split(",")]
            if t.header is None:
                try:
                    float(cells[0])
                except ValueError:
                    t.header = cells
                    t.names = cells[1:]
                    t.edges = {nm: [] for nm in t.names}
                    continue
                raise ResultsError("%s: no header line before the data" % path)
            if len(cells) != len(t.header):
                raise ResultsError("%s: row %d has %d cells, the header %d" % (path, t.n, len(cells), len(t.header)))
            if t.n == 0:
                t.t_first = float(cells[0])
            elif t.n == 1:
                t.t_second = float(cells[0])
            row = cells[1:]
            if row != last:
                for nm, c, old in zip(t.names, row, last or [None] * len(row)):
                    if c != old:
                        if c not in ("0", "1"):
                            raise ResultsError("%s: row %d, %s is %r (not 0 or 1)" % (path, t.n, nm, c))
                        t.edges[nm].append((t.n, int(c)))
                last = row
            t.n += 1
    if t.header is None or not t.n:
        raise ResultsError("%s: no data rows" % path)
    t.rate = _rate_from_comments(t.comments)
    if t.rate is None:
        if t.t_second is None:
            raise ResultsError("%s: one sample and no '#Sample rate' line: the rate is unknown" % path)
        t.rate = 1.0 / (t.t_second - t.t_first)
    return t


def _timescale(rate):
    """(timescale text, ns per unit, units per sample or None)."""
    period = 1e9 / rate
    for unit, ns in (("1 us", 1000), ("100 ns", 100), ("10 ns", 10), ("1 ns", 1)):
        q = period / ns
        if abs(q - round(q)) < 1e-9 and round(q) >= 1:
            return unit, ns, int(round(q))
    return "1 ns", 1, None


def _vname(col):
    """A VCD variable name for a CSV column: "DIO  3" -> "dio3"."""
    return "".join(c for c in col.lower() if c.isalnum() or c == "_") or "c"


def _ids(names):
    out = {}
    for i, n in enumerate(names):
        a, b = divmod(i, 94)
        out[n] = chr(33 + b) if a == 0 else chr(33 + a - 1) + chr(33 + b)
    return out


def write_vcd_gz(table, path):
    """The table as an edge-only VCD, gzipped (the module's docstring)."""
    unit, ns, per = _timescale(table.rate)

    def t_of(k):
        return k * per if per is not None else int(round(k * 1e9 / table.rate))
    meta = dict(rate=table.rate, n=table.n, t_first=table.t_first, header=table.header,
                comments=table.comments, writer="tools/bench_results.py")
    ids = _ids(table.names)
    ev = sorted((t_of(k), i, n, v) for i, n in enumerate(table.names) for k, v in table.edges[n])
    with _gz_text(path) as f:
        f.write("$comment\n%s\n$end\n" % json.dumps(meta))
        f.write("$timescale %s $end\n$scope module ad3 $end\n" % unit)
        for n in table.names:
            f.write("$var wire 1 %s %s $end\n" % (ids[n], _vname(n)))
        f.write("$upscope $end\n$enddefinitions $end\n")
        cur = None
        for t, _, n, v in ev:
            if t != cur:
                f.write("#%d\n" % t)
                cur = t
            f.write("%d%s\n" % (v, ids[n]))
        f.write("#%d\n" % t_of(table.n))
    return path


@contextlib.contextmanager
def _gz_text(path):
    raw = open(path, "wb")
    gz = gzip.GzipFile(filename=os.path.basename(path)[:-3], mode="wb", fileobj=raw, mtime=0)
    w = io.TextIOWrapper(gz, newline="\n")
    try:
        yield w
    finally:
        w.close()
        raw.close()


def read_vcd_table(path):
    """A VCD written by write_vcd_gz back as a Table (samples restored)."""
    with open_text(path) as f:
        text = f.read()
    head, _, body = text.partition("$enddefinitions")
    if not head.startswith("$comment"):
        raise ResultsError("%s: not written by bench_results.py (no $comment block)" % path)
    meta = json.loads(head[len("$comment"):head.index("$end")].strip())
    toks = head.split()
    unit = None
    names_by_id = {}
    for i, tok in enumerate(toks):
        if tok == "$timescale":
            unit = " ".join(toks[i + 1:toks.index("$end", i)])
        elif tok == "$var":
            names_by_id[toks[i + 3]] = toks[i + 4]
    ns = {"1 us": 1000, "100 ns": 100, "10 ns": 10, "1 ns": 1}[unit]
    t = Table()
    t.comments, t.header, t.rate, t.n, t.t_first = meta["comments"], meta["header"], meta["rate"], meta["n"], \
        meta["t_first"]
    t.names = t.header[1:]
    by_name = {v: k for k, v in names_by_id.items()}                     # vcd name -> id
    id_to_col = {by_name[_vname(n)]: n for n in t.names}
    t.edges = {n: [] for n in t.names}
    period_units = 1e9 / t.rate / ns
    cur = 0
    for tok in body.split()[1:]:
        if tok.startswith("#"):
            cur = int(tok[1:])
            continue
        v, ident = int(tok[0]), tok[1:]
        k = int(round(cur / period_units))
        e = t.edges[id_to_col[ident]]
        if not e or e[-1][1] != v:
            e.append((k, v))
    return t


def write_csv(table, path):
    """The table as a WaveForms-style CSV: its comments, its header, one row
    a sample (the time column recomputed from the first time and the
    rate)."""
    cols = {n: iter(table.samples(n)) for n in table.names}
    step = 1.0 / table.rate
    with open(path, "w") as f:
        for c in table.comments:
            f.write(c + "\n")
        f.write("\n" + ",".join(table.header) + "\n")
        for k in range(table.n):
            f.write("%.10g,%s\n" % (table.t_first + k * step, ",".join(str(next(cols[n])) for n in table.names)))
    return path


def csv_to_vcd_gz(csv_path, vcd_path):
    t = read_csv(csv_path)
    write_vcd_gz(t, vcd_path)
    return t


def channel(table, dio):
    """A table's column for DIO line `dio` (WaveForms writes "DIO  3")."""
    for n in table.names:
        if n.replace(" ", "").lower() == "dio%d" % dio:
            return n
    raise ResultsError("no DIO %d in the recording (have: %s)" % (dio, ", ".join(table.names)))


def read_any(path):
    """A Table from a WaveForms CSV (plain or gzipped) or a VCD of
    write_vcd_gz."""
    if path.endswith(".vcd") or path.endswith(".vcd.gz"):
        return read_vcd_table(path)
    return read_csv(path)


def sigrok_vcd(table, path, signals, t0_ns=None, t1_ns=None):
    """A VCD for sigrok of some channels ({vcd name: DIO}), from t0_ns to
    t1_ns (the whole table by default), in the finest power-of-ten
    timescale at or under the sample period, so sigrok's VCD input sees
    the samples at about the recording's own rate. Times start at t0."""
    period = 1e9 / table.rate
    res = 1
    while res * 10 <= period + 1e-9:
        res *= 10
    unit = {1: "1 ns", 10: "10 ns", 100: "100 ns", 1000: "1 us", 10000: "10 us"}[min(res, 10000)]
    t0 = 0 if t0_ns is None else t0_ns
    t1 = table.t_end_ns() if t1_ns is None else min(t1_ns, table.t_end_ns())
    names = sorted(signals)
    ids = _ids(names)
    ev = []
    for n in names:
        e = table.edges_ns(channel(table, signals[n]))
        lv = e[0][1]
        for t, v in e:
            if t <= t0:
                lv = v
        ev.append((0, n, lv))
        for t, v in e:
            if t0 < t < t1:
                ev.append((int(round((t - t0) / res)), n, v))
    ev.sort(key=lambda x: (x[0], x[1]))
    with open(path, "w") as f:
        f.write("$timescale %s $end\n$scope module ad3 $end\n" % unit)
        for n in names:
            f.write("$var wire 1 %s %s $end\n" % (ids[n], n))
        f.write("$upscope $end\n$enddefinitions $end\n")
        cur = None
        for t, n, v in ev:
            if t != cur:
                f.write("#%d\n" % t)
                cur = t
            f.write("%d%s\n" % (v, ids[n]))
        f.write("#%d\n" % max(int(round((t1 - t0) / res)), (ev[-1][0] + 1) if ev else 1))
    return path, t0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("vcd", help="a WaveForms CSV to an edge-only VCD, gzipped (lossless)")
    v.add_argument("csv")
    v.add_argument("out")
    c = sub.add_parser("csv", help="such a VCD back to the CSV's table")
    c.add_argument("vcd")
    c.add_argument("out")
    a = ap.parse_args(argv)
    if a.cmd == "vcd":
        t = csv_to_vcd_gz(a.csv, a.out)
        print("%s: %d samples at %g Hz, %d channels, %d edges -> %s (%d bytes)"
              % (a.csv, t.n, t.rate, len(t.names), sum(len(e) - 1 for e in t.edges.values()), a.out,
                 os.path.getsize(a.out)))
    else:
        t = read_vcd_table(a.vcd)
        write_csv(t, a.out)
        print("%s: %d samples at %g Hz -> %s" % (a.vcd, t.n, t.rate, a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
